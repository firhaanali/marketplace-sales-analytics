"""
Lazada order sync → clean_sales (mirror shopee_sync).

Mapping field (verified live 2026-06-29 via /orders/get + /order/items/get):
  order.order_id / order_number, order.statuses[], order.created_at, payment_method
  item.sku (=seller_sku), item.name (=product_name), item.variation,
  item.paid_price (=net buyer bayar stlh voucher), item.voucher_platform (subsidi),
  item.order_item_id, item.buyer_id, item.payment_time (ms)

Fee/settlement: Lazada fee ada di /finance/transaction/details/get. Sampai
dikalibrasi dgn order yg sudah settle, status di-set 'belum_turun' (pending) →
TIDAK dihitung ke laba (aman, tak overstate). Order return/cancel/hilang →
settlement 'dibatalkan'.

Status: peta lengkap di _STATUS (Belum Bayar / Diproses / Siap Dikirim /
Dikirim / Selesai / Retur / Dibatalkan). Waktu kirim/sampai/batal TIDAK ada di
/order/items/get — diperkirakan dari updated_at item saat status itu pertama
terlihat (waktu_status + _jangan_geser_waktu).
"""
from __future__ import annotations

from datetime import date, datetime, timezone, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import CleanSales, OAuthToken, ApiSyncLog
from repositories.clean_sales_repo import upsert_clean_sales
from services.profit_fact import bangun_ulang as bangun_ulang_profit_fact
from services.hpp_lookup import get_hpp_bulk
from services.joiner import join_with_hpp
from services.calculator import calculate_profit
from services.lazada_client import LazadaClient
from services.lazada_keuangan import ringkas as ringkas_keuangan, terapkan as terapkan_keuangan
from services.pipeline.utils import clean_str
from services.hpp_lookup import tanggal_hpp

logger = get_logger(__name__)

# Status item Lazada → (status tersimpan, settlement_status). Teks tersimpan
# memakai kata yang dikenali services/status_pesanan.STATUS_BUCKET — itulah
# yang dibaca halaman Pesanan dan Stok Gudang.
#
# Dulu semua yang bukan batal/delivered jatuh ke "Diproses": pesanan yang
# SUDAH dikirim tampil "Diproses" (staff bisa mengira belum dikemas), dan
# paket yang diretur atau hilang di ekspedisi dicatat "Dibatalkan" — bagi
# Stok Gudang itu berarti barangnya tidak pernah keluar.
_BELUM_BAYAR = ("Belum Bayar", "belum_turun")
_DIPROSES = ("Diproses", "belum_turun")
_SIAP_KIRIM = ("Siap Dikirim", "belum_turun")
_DIKIRIM = ("Dikirim", "belum_turun")
_SELESAI = ("Selesai", "belum_turun")
_BATAL = ("Dibatalkan", "dibatalkan")
_STATUS: dict[str, tuple[str, str]] = {
    "unpaid": _BELUM_BAYAR,
    "pending": _DIPROSES, "topack": _DIPROSES, "packed": _DIPROSES, "repacked": _DIPROSES,
    "ready_to_ship": _SIAP_KIRIM, "ready_to_ship_pending": _SIAP_KIRIM, "toship": _SIAP_KIRIM,
    "shipped": _DIKIRIM, "shipping": _DIKIRIM,
    "delivered": _SELESAI, "confirmed": _SELESAI,
    "canceled": _BATAL, "cancelled": _BATAL,
    # Paket kembali ke penjual: barang sudah keluar dan (semestinya) pulang —
    # muncul di Stok Gudang → Retur masuk sampai diterima staff.
    "failed": ("Retur (gagal kirim)", "dibatalkan"),
    "failed_delivery": ("Retur (gagal kirim)", "dibatalkan"),
    "returned": ("Retur", "dibatalkan"),
    "shipped_back": ("Retur (dikirim balik)", "dibatalkan"),
    "shipped_back_success": ("Retur (dikirim balik)", "dibatalkan"),
    "shipped_back_failed": ("Retur (dikirim balik)", "dibatalkan"),
    # Hilang/rusak di ekspedisi: barang sudah pergi dan TIDAK kembali (Lazada
    # mengganti). Ember "selesai" supaya Stok Gudang menghitungnya keluar;
    # settlement tetap dibatalkan seperti sebelumnya (tidak masuk laba).
    "lost": ("Hilang di ekspedisi (selesai)", "dibatalkan"),
    "lost_by_3pl": ("Hilang di ekspedisi (selesai)", "dibatalkan"),
    "damaged": ("Rusak di ekspedisi (selesai)", "dibatalkan"),
    "damaged_by_3pl": ("Rusak di ekspedisi (selesai)", "dibatalkan"),
    "package_scrapped": ("Paket dimusnahkan (selesai)", "dibatalkan"),
}
_KOLOM_WAKTU = {"shipped": "shipped_time", "shipping": "shipped_time",
                "delivered": "delivered_time", "confirmed": "delivered_time",
                "canceled": "cancelled_time", "cancelled": "cancelled_time"}


def _parse_dt(s: str | None):
    if not s:
        return None
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%d %H:%M:%S %z")
    except (ValueError, TypeError):
        return None


def _kode(st: str | None) -> str:
    return (st or "").strip().lower().replace(" ", "_")


def _map_status(st: str | None) -> tuple[str, str]:
    """Lazada status → (order_status, settlement_status).

    Yang belum selesai → belum_turun (belum dihitung laba sampai fee dari
    finance masuk). Status yang tidak dikenal → "Diproses": tetap dihitung
    dipesan di Stok Gudang (aman — tersedia tidak berlebih), dan dicatat di
    log supaya bisa ditambahkan ke peta.
    """
    return _STATUS.get(_kode(st), _DIPROSES)


def waktu_status(st: str | None, diubah: datetime | None) -> dict[str, datetime | None]:
    """Perkiraan waktu kirim / sampai / batal dari `updated_at` item.

    /order/items/get tidak membawa waktu kirim. Saat item terlihat berstatus
    shipped, updated_at-nya = saat status itu berubah — perkiraan terbaik
    tanpa panggilan tambahan. Hanya diisi bila belum pernah tercatat
    (sync_lazada_orders mengosongkannya untuk baris yang sudah punya), supaya
    pembaruan item berikutnya tidak menggeser waktu kirim.
    """
    out: dict[str, datetime | None] = {"shipped_time": None, "delivered_time": None,
                                       "cancelled_time": None}
    kolom = _KOLOM_WAKTU.get(_kode(st))
    if kolom and diubah:
        out[kolom] = diubah
    return out


async def get_connected_shop_ids(db: AsyncSession) -> list[str]:
    now = datetime.now(timezone.utc)
    rows = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.marketplace == "lazada",
            OAuthToken.is_active == True,  # noqa: E712
        ).order_by(OAuthToken.created_at, OAuthToken.id)
    )).scalars().all()
    return [r.shop_id for r in rows if not (r.expires_at and r.expires_at < now)]


async def _jangan_geser_waktu(db: AsyncSession, rows: list[dict]) -> None:
    """Kosongkan perkiraan waktu yang SUDAH tercatat untuk baris itu.

    Upsert memakai COALESCE(baru, lama): nilai baru yang terisi selalu
    menang. Tanpa ini, setiap sync selama paket di jalan menggeser waktu
    kirim ke updated_at terbaru — dan Stok Gudang bisa memotong barang yang
    sudah keluar SEBELUM hitung fisik sekali lagi.
    """
    kunci = [r["order_item_key"] for r in rows]
    ada = {}
    for i in range(0, len(kunci), 500):
        for r in (await db.execute(
            select(CleanSales.order_item_key, CleanSales.shipped_time,
                   CleanSales.delivered_time, CleanSales.cancelled_time)
            .where(CleanSales.order_item_key.in_(kunci[i:i + 500]))
        )).all():
            ada[r.order_item_key] = r
    for row in rows:
        lama = ada.get(row["order_item_key"])
        if lama is None:
            continue
        for kol in ("shipped_time", "delivered_time", "cancelled_time"):
            if getattr(lama, kol) is not None:
                row[kol] = None


async def sync_lazada_orders(db: AsyncSession, shop_id: str, periode: str) -> dict:
    y, m = map(int, periode.split("-"))
    created_after = datetime(y, m, 1, tzinfo=timezone(timedelta(hours=7)))

    client = await LazadaClient.from_db(db, shop_id)
    rows: list[dict] = []
    tak_dikenal: set[str] = set()
    n_orders = 0
    gagal_item = 0
    async with client:
        async for order in client.iter_orders(created_after=created_after):
            n_orders += 1
            order_id = str(order.get("order_id") or order.get("order_number") or "")
            if not order_id:
                continue
            created = _parse_dt(order.get("created_at"))
            bulan = created.strftime("%Y-%m") if created else periode
            statuses = order.get("statuses") or []
            order_st = statuses[0] if statuses else None
            payment_method = order.get("payment_method") or ""

            try:
                items = await client.get_order_items(order_id)
            except Exception as e:
                # Pesanan ini tidak tercatat → Stok Gudang tidak memotongnya. Dihitung
                # supaya penjadwal menahan cermin stok (audit S2), bukan dilewati diam-diam.
                logger.warning("Lazada get_order_items %s gagal: %s", order_id, e)
                gagal_item += 1
                continue

            for it in items:
                oik = f"{order_id}_{it.get('order_item_id')}"
                seller_sku = clean_str(it.get("sku")) or f"lazada_{it.get('sku_id')}"
                st = it.get("status") or order_st
                order_status, settlement_status = _map_status(st)
                if _kode(st) not in _STATUS:
                    tak_dikenal.add(_kode(st))
                paid_price = float(it.get("paid_price") or 0)
                voucher_platform = float(it.get("voucher_platform") or 0)
                pay_dt = None
                if it.get("payment_time"):
                    try:
                        pay_dt = datetime.fromtimestamp(int(it["payment_time"]) / 1000, tz=timezone.utc)
                    except (ValueError, TypeError, OSError):
                        pay_dt = None
                pay_dt = pay_dt or created

                rows.append({
                    "order_item_key":      oik,
                    "order_id":            order_id,
                    "seller_sku":          seller_sku,
                    "variation":           clean_str(it.get("variation")) or None,
                    "product_name":        clean_str(it.get("name")) or None,
                    "quantity":            1,   # Lazada: 1 item-row = 1 unit
                    "marketplace":         "lazada",
                    "bulan":               bulan,
                    "order_status":        order_status,
                    "settlement_status":   settlement_status,
                    "net_sales":           round(paid_price, 2),
                    "total_fees":          0.0,   # TODO(finance): kalibrasi dari transaction details
                    "platform_commission": 0.0,
                    "affiliate_commission":0.0,
                    "platform_discounts":  round(voucher_platform, 2),
                    "settlement_amount":   0.0,
                    "handling_fee":        0.0,
                    "payment_method":      payment_method,
                    "buyer_user_id":       str(it.get("buyer_id") or ""),
                    "buyer_username":      str(it.get("buyer_id") or ""),
                    "paid_time":           pay_dt,
                    # Pengiriman: sudah ada di /order/items/get, tanpa panggilan
                    # tambahan. Kosong (None) tidak menimpa nilai lama (COALESCE).
                    "tracking_id":            clean_str(it.get("tracking_code")) or None,
                    "shipping_provider_name": clean_str(it.get("shipment_provider")) or None,
                    "cancel_by":     (clean_str(it.get("cancel_return_initiator")) or None)
                                     if settlement_status == "dibatalkan" else None,
                    "cancel_reason": (clean_str(it.get("reason")) or None)
                                     if settlement_status == "dibatalkan" else None,
                    **waktu_status(st, _parse_dt(it.get("updated_at"))),
                })

        # Keuangan: pesanan bulan X bisa cair/diretur jauh sesudahnya (koreksi komisi Mei
        # muncul Agustus), jadi jendelanya lebar. Gagal dibaca = pesanan tetap menunggu dana.
        keuangan: dict = {}
        try:
            akhir = min(datetime.now(timezone.utc), created_after + timedelta(days=150))
            keuangan = ringkas_keuangan([t async for t in client.iter_finance(created_after, akhir)])
        except Exception as e:
            logger.warning("Lazada keuangan gagal dibaca: %s", e)

    n_lunas, retur_lazada = terapkan_keuangan(rows, keuangan)
    if n_lunas or retur_lazada:
        logger.info("Lazada keuangan: %d item lunas, %d retur", n_lunas, len(retur_lazada))

    if tak_dikenal:
        logger.warning("Lazada: status tak dikenal %s — dicatat 'Diproses'", sorted(tak_dikenal))
    if rows:
        await _jangan_geser_waktu(db, rows)

    if not rows:
        # Tetap update stempel sync walau 0 order — biar tak terlihat "macet"
        # (Lazada sering 0 order baru karena penjualan minim).
        try:
            await db.execute(
                OAuthToken.__table__.update()
                .where(OAuthToken.marketplace == "lazada", OAuthToken.shop_id == shop_id)
                .values(last_synced_at=datetime.now(timezone.utc))
            )
            await db.commit()
        except Exception:
            pass
        return {"shop_id": shop_id, "periode": periode, "records_saved": 0,
                "orders": n_orders, "gagal_item": gagal_item, "note": "tidak ada item order"}

    df = pd.DataFrame(rows)

    try:
        sku_tanggal = [
            (r["seller_sku"], tanggal_hpp(r["paid_time"]))
            for _, r in df.iterrows() if pd.notna(r.get("paid_time"))
        ]
        hpp_map = await get_hpp_bulk(db, sku_tanggal, marketplace="lazada")
        df = join_with_hpp(df, hpp_map)
    except Exception as e:
        logger.warning("Lazada HPP lookup skip: %s", e)
        df["hpp_per_unit"] = None
        df["hpp_tersedia"] = False

    try:
        df = calculate_profit(df)
    except Exception as e:
        logger.warning("Lazada profit calc skip: %s", e)

    await upsert_clean_sales(db, df, shop_id=shop_id)

    if retur_lazada:
        try:
            from repositories.return_losses_repo import upsert_return_losses
            from services.parsers.base_parser import ParsedReturn
            await upsert_return_losses(db, [ParsedReturn(bulan=periode, marketplace="lazada", **x)
                                            for x in retur_lazada])
        except Exception as e:
            logger.warning("Lazada kerugian retur skip: %s", e)

    try:
        # Klien pesanan sudah ditutup di atas (httpx tidak bisa dibuka ulang) -> klien baru.
        async with await LazadaClient.from_db(db, shop_id) as klien_iklan:
            await simpan_biaya_iklan(db, klien_iklan, shop_id, periode)
    except Exception as e:  # noqa: BLE001 — iklan tak boleh menggagalkan sinkron pesanan
        logger.warning("Lazada biaya iklan skip: %s", e)

    try:
        await bangun_ulang_profit_fact(db, "lazada", {str(b) for b in df["bulan"].dropna().tolist()})
    except Exception as e:
        logger.warning("Lazada profit_fact skip: %s", e)

    await db.commit()
    try:
        await db.execute(
            OAuthToken.__table__.update()
            .where(OAuthToken.marketplace == "lazada", OAuthToken.shop_id == shop_id)
            .values(last_synced_at=datetime.now(timezone.utc))
        )
        await db.commit()
    except Exception:
        pass

    return {"shop_id": shop_id, "periode": periode, "records_saved": len(df),
            "orders": n_orders, "gagal_item": gagal_item}


IKLAN_BIZ = ("sponsoredSearch", "sponsoredDisplay", "sponsoredAffiliate", "sponsoredProducts")


def rentang_iklan(periode: str, hari_ini: date) -> tuple[date, date] | None:
    y, m = map(int, periode.split("-"))
    awal = date(y, m, 1)
    akhir = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    akhir = min(akhir, hari_ini - timedelta(days=1))
    return (awal, akhir) if akhir >= awal else None


async def simpan_biaya_iklan(db: AsyncSession, client, shop_id: str, periode: str) -> float | None:
    from repositories.ads_cost_repo import upsert_ads_cost
    from services.parsers.tiktok_parser import ParsedAdsCost

    r = rentang_iklan(periode, datetime.now(timezone(timedelta(hours=7))).date())
    if not r:
        return None
    awal, akhir = r
    panjang = (akhir - awal).days + 1
    total, detail = 0.0, []
    for biz in IKLAN_BIZ:
        d = await client._request("/sponsor/solutions/report/getReportOverview", {
            "startDate": awal.isoformat(), "endDate": akhir.isoformat(),
            "lastStartDate": (awal - timedelta(days=panjang)).isoformat(),
            "lastEndDate": (akhir - timedelta(days=panjang)).isoformat(),
            "useRtTable": "false", "bizCode": biz,
        })
        ini = ((d or {}).get("result") or {}).get("reportOverviewDetailDTO") or {}
        belanja = float(ini.get("spend") or 0)
        total += belanja
        detail.append({"bizCode": biz, **ini})
    await upsert_ads_cost(db, [ParsedAdsCost(bulan=periode, marketplace="lazada", tipe="gmv_ads",
                                             jumlah=panjang, total_amount=-round(total, 2), raw_detail=detail)],
                          shop_id=shop_id)
    return round(total, 2)


def periode_sinkron(sekarang: datetime) -> list[str]:
    """Bulan berjalan + bulan lalu (audit U3).

    Pesanan Lazada ditarik per bulan DIBUAT; pesanan akhir bulan lalu yang baru
    terkirim/selesai/cair bulan ini tidak pernah diperbarui bila hanya bulan
    berjalan yang disinkron — statusnya beku "Diproses" dan labanya tak masuk.
    """
    kini = f"{sekarang.year:04d}-{sekarang.month:02d}"
    lalu = (f"{sekarang.year - 1}-12" if sekarang.month == 1
            else f"{sekarang.year:04d}-{sekarang.month - 1:02d}")
    return [kini, lalu]


async def _sync_satu_periode(db: AsyncSession, sid: str, periode: str) -> dict:
    log_row = ApiSyncLog(marketplace="lazada", shop_id=sid, sync_type="full",
                         status="running", periode=periode)
    db.add(log_row)
    await db.commit()
    try:
        res = await sync_lazada_orders(db, sid, periode)
        log_row.status = "error" if res.get("gagal_item") else "success"
        if res.get("gagal_item"):
            log_row.error_message = f"{res['gagal_item']} pesanan gagal dibaca item-nya"
        log_row.records_saved = int(res.get("records_saved", 0) or 0)
        log_row.records_fetched = int(res.get("orders", 0) or 0)
        log_row.finished_at = datetime.now(timezone.utc)
        await db.commit()
        return res
    except Exception as e:
        logger.warning("Auto Lazada sync shop=%s periode=%s gagal: %s", sid, periode, e)
        log_row.status = "error"
        log_row.error_message = str(e)[:500]
        log_row.finished_at = datetime.now(timezone.utc)
        await db.commit()
        return {"error": str(e)[:200]}


async def auto_sync_all_lazada_shops(db: AsyncSession) -> dict[str, dict]:
    results: dict[str, dict] = {}
    shop_ids = await get_connected_shop_ids(db)
    kini, lalu = periode_sinkron(datetime.now(timezone.utc))
    for sid in shop_ids:
        res = await _sync_satu_periode(db, sid, kini)
        res_lalu = await _sync_satu_periode(db, sid, lalu)
        # Satu ringkasan per toko: gagal di bulan mana pun = toko gagal, karena
        # pesanan yang tak terbaca membuat stok "dipesan" terlalu rendah.
        if "error" in res_lalu and "error" not in res:
            res = {**res, "error": f"bulan {lalu}: {res_lalu['error']}"}
        res = {**res, "gagal_item": int(res.get("gagal_item", 0) or 0)
                                    + int(res_lalu.get("gagal_item", 0) or 0),
               "bulan_lalu": res_lalu}
        results[sid] = res
    return results
