from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ApiSyncLog, OAuthToken
from repositories.clean_sales_repo import upsert_clean_sales
from services.profit_fact import bangun_ulang as bangun_ulang_profit_fact
from repositories.fake_account_repo import mark_fake_orders, get_active_fake_patterns, apply_fake_flags_df, propagate_fake_by_user_id
from repositories.ads_cost_repo import upsert_ads_cost
from repositories.return_losses_repo import upsert_return_losses
from services.parsers.tiktok_parser import ParsedAdsCost
from services.parsers.base_parser import ParsedReturn
from services.hpp_lookup import get_hpp_bulk
from services.joiner import join_with_hpp
from services.calculator import calculate_profit
from services.tiktok_client import TikTokClient, TikTokOrder, TikTokSettlement
from services.pipeline.utils import clean_str
from services.rincian_biaya import bagi
from services.key_helpers import (
    phone_key as canonical_phone_key,
    address_key as canonical_address_key,
    recipient_key as canonical_recipient_key,
)

import pandas as pd
from services.hpp_lookup import tanggal_hpp

logger = get_logger(__name__)


TIKTOK_STATUS_MAP = {
    "UNPAID":                "pending",
    "ON_HOLD":               "pending",
    "AWAITING_SHIPMENT":     "diproses",
    "AWAITING_COLLECTION":   "diproses",
    "IN_TRANSIT":            "dikirim",
    "DELIVERED":             "selesai",
    "COMPLETED":             "selesai",
    "CANCELLED":             "dibatalkan",
}


def _map_status(tiktok_status: str) -> str:
    return TIKTOK_STATUS_MAP.get(tiktok_status.upper(), tiktok_status.lower())


_WIB = timezone(timedelta(hours=7))


def _ts_to_dt(ts: int | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _bulan(ts: int | None) -> str | None:
    """Month in WIB like Seller Center and the manual upload; the UTC month put orders placed on the 1st
    before 07:00 WIB into the previous month."""
    dt = _ts_to_dt(ts)
    if not dt:
        return None
    return dt.astimezone(_WIB).strftime("%Y-%m")


def _address_key(order: TikTokOrder) -> str | None:
    return canonical_address_key(
        country=None,
        province=order.province,
        city=order.city,
        district=order.district,
        detail_address=order.detail_address,
    )


def _phone_key(phone: str | None) -> str | None:
    return canonical_phone_key(phone)


def _recipient_key(name: str | None) -> str | None:
    return canonical_recipient_key(name)


def _gabung_per_sku(line_items: list[dict]) -> list[dict]:
    """Satu baris per sku_id. API 202309 bisa memecah pembelian 2 unit SKU yang sama menjadi
    2 line item ber-sku_id sama; tanpa digabung keduanya berkunci order_item_key yang sama dan
    upsert hanya menyimpan satu (qty & omzet setengahnya)."""
    per: dict[str, dict] = {}
    for idx, li in enumerate(line_items):
        sid = str(li.get("sku_id", f"sku_{idx}"))
        qty = int(li.get("quantity", 1) or 1)
        net = float(li.get("sale_price", 0) or 0) * qty
        pd_ = float(li.get("platform_discount", 0) or 0) * qty
        g = per.get(sid)
        if g is None:
            per[sid] = {**li, "sku_id": sid, "quantity": qty, "_net": net, "_pd": pd_}
        else:
            g["quantity"] += qty
            g["_net"] += net
            g["_pd"] += pd_
    return list(per.values())


def _order_to_rows(
    order: TikTokOrder,
    settlement: TikTokSettlement | None,
) -> list[dict]:
    rows = []
    sku_list = _gabung_per_sku(order.sku_list or [])
    n_items  = len(sku_list)

    total_net = sum(sku["_net"] for sku in sku_list)

    _raw = order.raw or {}
    order_status_mapped  = _map_status(order.order_status)
    is_cancelled         = "batal" in order_status_mapped.lower() or "cancel" in order_status_mapped.lower()

    settle_status        = "belum_turun"
    settled_time         = None
    total_fees           = 0.0
    plat_disc            = 0.0
    settle_amount        = 0.0
    platform_commission  = 0.0
    affiliate_commission = 0.0
    rincian              = None

    if settlement:
        settle_status        = "lunas"
        settled_time         = _ts_to_dt(settlement.settlement_time)
        total_fees           = settlement.total_fees
        plat_disc            = settlement.platform_discount
        settle_amount        = settlement.settlement_amount
        platform_commission  = settlement.platform_commission
        affiliate_commission = settlement.affiliate_commission
        rincian              = settlement.rincian

    # Order batal = 'dibatalkan' (override), walau muncul di statement (settle = 0).
    if is_cancelled:
        settle_status = "dibatalkan"

    for sku in sku_list:
        sku_id    = sku["sku_id"]
        product_id_raw = sku.get("product_id")
        seller_sku = str(sku.get("seller_sku") or product_id_raw or sku_id)
        qty        = sku["quantity"]
        net_item   = sku["_net"]

        bobot = net_item / total_net if total_net > 0 else (1 / n_items if n_items else 0)

        order_item_key = f"{order.order_id}_{sku_id}"

        rows.append({
            "order_item_key": order_item_key,
            "order_id":       order.order_id,
            "seller_sku":     seller_sku,
            "tiktok_sku_id":     clean_str(sku.get("sku_id")),
            "tiktok_product_id": clean_str(product_id_raw),
            "variation":      clean_str(sku.get("sku_name") or sku.get("variation_name")),
            "product_name":   clean_str(sku.get("product_name")),
            "quantity":       qty,
            "marketplace":    "tiktok",

            "net_sales":      round(net_item, 2),
            "handling_fee":   0.0,

            "order_status":      order_status_mapped,
            "settlement_status": settle_status,

            "total_fees":           round(total_fees * bobot, 2),
            # Belum cair: diskon TikTok dari item pesanan (dasar laba estimasi). Saat cair
            # diganti angka statement.
            "platform_discounts":   round(plat_disc * bobot if settlement else sku["_pd"], 2),
            "settlement_amount":    round(settle_amount * bobot, 2),
            "platform_commission":  round(platform_commission * bobot, 2),
            "affiliate_commission": round(affiliate_commission * bobot, 2),
            "rincian_biaya":        bagi(rincian, bobot),

            "paid_time":    _ts_to_dt(order.create_time),
            "settled_time": settled_time,
            "bulan":        _bulan(order.create_time),

            "buyer_username":  order.buyer_username,
            "buyer_user_id":   order.buyer_username,   # API hanya kasih user_id numerik (= field ini)
            "is_fake_order":   False,

            "payment_method":   order.payment_method,
            "cancel_reason":    order.cancel_reason,
            "cancel_by":        order.cancel_by,
            "fulfillment_type": order.fulfillment_type,
            "tracking_id":      order.tracking_number,
            "shipping_provider_name": order.shipping_provider,

            "recipient_name":  order.recipient_name,
            "recipient_phone": order.recipient_phone,
            "zipcode":         order.zipcode,
            "province":        order.province,
            "city":            order.city,
            "district":        order.district,
            "detail_address":  order.detail_address,

            "address_key":   _address_key(order),
            "phone_key":     _phone_key(order.recipient_phone),
            "recipient_key": _recipient_key(order.recipient_name),

            "order_amount": order.total_amount,

            # Stempel waktu KEJADIAN, dibaca dari raw karena TikTokOrder
            # tidak membawanya. Nama field dipastikan lewat
            # /sync/probe-waktu-order atas 21 pesanan DELIVERED nyata — 21
            # dari 21 mengisi ketiganya. JANGAN pakai field *_sla_time:
            # itu TENGGAT, bukan kejadian, dan memetakannya sebagai
            # delivered_time akan menandai barang "sudah sampai" padahal
            # baru dijadwalkan.
            "rts_time":       _ts_to_dt(_raw.get("rts_time")),
            "shipped_time":   _ts_to_dt(_raw.get("collection_time")),
            "delivered_time": _ts_to_dt(_raw.get("delivery_time")),
            "cancelled_time": _ts_to_dt(_raw.get("cancel_time")),

            # TENGGAT. `shipping_due_time` dan `rts_sla_time` membawa nilai
            # yang sama pada pesanan yang diperiksa; keduanya dibaca supaya
            # satu nama field yang hilang tidak mengosongkan kolomnya.
            "shipping_due_time": _ts_to_dt(_raw.get("shipping_due_time")
                                           or _raw.get("rts_sla_time")),
            "cancel_sla_time":   _ts_to_dt(_raw.get("cancel_order_sla_time")),

            # TIKTOK_SHOP or TOKOPEDIA — proven by /sync/probe-asal-pesanan (26 Nov 2026: 1 of 1,500).
            "kanal_asal": clean_str(_raw.get("commerce_platform")),
        })

    return rows


def pilih_settlement(settlements: list) -> dict:
    """Satu transaksi settlement per pesanan. Transaksi refund (settlement negatif) tidak
    boleh menimpa settlement asli — refund dicatat terpisah di return_losses (audit U9,
    sama dengan joiner jalur upload). Negatif hanya dipakai bila itu satu-satunya."""
    per: dict = {}
    for s in settlements:
        lama = per.get(s.order_id)
        if lama is None or s.settlement_amount >= 0 or lama.settlement_amount < 0:
            if lama is not None and s.settlement_amount < 0 <= lama.settlement_amount:
                continue
            per[s.order_id] = s
    return per


@dataclass
class SyncResult:
    success: bool = False
    orders_fetched: int = 0
    settlements_fetched: int = 0
    records_saved: int = 0
    fake_orders: int = 0
    error: str | None = None
    steps: list[dict] = field(default_factory=list)

    def add_step(self, nama: str, status: str, detail: str = ""):
        self.steps.append({"nama": nama, "status": status, "detail": detail})
        logger.info("[sync_step] %s — %s: %s", nama, status, detail)


async def sync_tiktok_orders(
    db: AsyncSession,
    shop_id: str,
    periode: str | None = None,
    from_ts: int | None = None,
    to_ts:   int | None = None,
    on_step: Callable[[dict], None] | None = None,
) -> SyncResult:
    from calendar import monthrange

    if periode:
        year, month = map(int, periode.split("-"))
        _, last_day = monthrange(year, month)
        # The WIB month, the same boundary as `bulan`.
        from_ts = int(datetime(year, month, 1, 0, 0, 0, tzinfo=_WIB).timestamp())
        to_ts   = int(datetime(year, month, last_day, 23, 59, 59, tzinfo=_WIB).timestamp())
    elif from_ts is None or to_ts is None:
        raise ValueError("Harus isi periode atau from_ts+to_ts")

    range_label = periode or f"{datetime.fromtimestamp(from_ts, tz=timezone.utc).strftime('%Y-%m-%d')} s/d {datetime.fromtimestamp(to_ts, tz=timezone.utc).strftime('%Y-%m-%d')}"

    result = SyncResult()
    log_row: ApiSyncLog | None = None

    def _step(nama: str, status: str, detail: str = ""):
        result.add_step(nama, status, detail)
        if on_step:
            on_step({"nama": nama, "status": status, "detail": detail})

    log_row = ApiSyncLog(
        marketplace  = "tiktok",
        shop_id      = shop_id,
        sync_type    = "incremental" if not periode else "full",
        status       = "running",
        periode      = periode or range_label,
    )
    db.add(log_row)
    # Commit segera agar connection dikembalikan ke pool sebelum TikTok API calls.
    # Ini mencegah "connection is closed" karena idle timeout saat fetch ribuan order.
    await db.commit()

    try:
        try:
            client = await TikTokClient.from_db(db, shop_id)
        except ValueError as e:
            _step("Inisialisasi client", "error", str(e))
            result.error = str(e)
            return await _finalize(db, log_row, result)

        # from_db() membuka implicit transaction (SELECT token).
        # Commit sekarang agar connection dikembalikan ke pool
        # sebelum TikTok API calls yang bisa makan waktu menit-an.
        await db.commit()

        async with client:
            _step("Mengambil data order", "running", f"Mengambil order {range_label}...")
            orders: list[TikTokOrder] = []
            try:
                # Incremental sync (periode=None): filter by update_time agar
                # order lama yang statusnya berubah (misal IN_TRANSIT→COMPLETED)
                # ikut ter-update di database.
                async for order in client.iter_orders(
                    from_ts, to_ts, use_update_time=not bool(periode)
                ):
                    orders.append(order)
            except Exception as e:
                _step("Mengambil data order", "error", str(e))
                result.error = str(e)
                return await _finalize(db, log_row, result)

            result.orders_fetched = len(orders)
            _step("Mengambil data order", "ok", f"{len(orders)} order ditemukan")

            if not orders:
                _step("Tidak ada data", "ok", f"Tidak ada order baru untuk {range_label}")
                result.success = True
                return await _finalize(db, log_row, result)

            settlements: list[TikTokSettlement] = []
            settlement_ok = True
            if periode:
                _step("Mengambil data settlement", "running", f"Mengambil settlement bulan {periode}...")
                try:
                    async for s in client.iter_settlements(periode):
                        settlements.append(s)
                except Exception as e:
                    # Gagal (mis. 429 setelah backoff habis). Jangan simpan GMV/retur
                    # parsial — biarkan data sebelumnya utuh, user bisa sync ulang.
                    settlement_ok = False
                    _step("Mengambil data settlement", "warning", f"Settlement tidak lengkap: {e}")
                    settlements = []
                result.settlements_fetched = len(settlements)
                if settlement_ok:
                    _step("Mengambil data settlement", "ok", f"{len(settlements)} settlement ditemukan")

        _step("Gabungkan order + settlement", "running")

        settlement_by_order = pilih_settlement(settlements)

        all_rows: list[dict] = []
        for order in orders:
            settle = settlement_by_order.get(order.order_id)
            rows = _order_to_rows(order, settle)
            all_rows.extend(rows)

        if not all_rows:
            _step("Gabungkan order + settlement", "warning", "Tidak ada item dalam order")
            result.success = True
            return await _finalize(db, log_row, result)

        df = pd.DataFrame(all_rows)
        n_settled = int((df["settlement_status"] == "lunas").sum())
        _step(
            "Gabungkan order + settlement",
            "ok",
            f"{len(df)} baris, {n_settled} sudah settlement",
        )

        _step("Lookup HPP", "running")
        try:
            sku_tanggal = [
                (row["seller_sku"], tanggal_hpp(row["paid_time"]))
                for _, row in df.iterrows()
                if pd.notna(row.get("paid_time"))
            ]
            hpp_map = await get_hpp_bulk(db, sku_tanggal)
            df = join_with_hpp(df, hpp_map)
            n_hpp = int(df.get("hpp_tersedia", pd.Series(dtype=bool)).sum())
            _step("Lookup HPP", "ok" if n_hpp > 0 else "warning", f"{n_hpp}/{len(df)} baris punya HPP")
        except Exception as e:
            _step("Lookup HPP", "warning", f"HPP skip: {e}")

        _step("Kalkulasi profit", "running")
        try:
            df = calculate_profit(df)
            n_profit = int(df["laba_bersih"].notna().sum())
            _step("Kalkulasi profit", "ok", f"{n_profit} baris profit dihitung")
        except Exception as e:
            _step("Kalkulasi profit", "warning", f"Profit skip: {e}")

        _step("Simpan transaksi", "running")
        try:
            await upsert_clean_sales(db, df, shop_id=shop_id)
            result.records_saved = len(df)
            _step("Simpan transaksi", "ok", f"{len(df)} baris di-upsert ke clean_sales")
        except Exception as e:
            await db.rollback()
            _step("Simpan transaksi", "error", str(e))
            result.error = str(e)
            return await _finalize(db, log_row, result)

        if periode and settlement_ok:
            ads_records = getattr(client, "ads_records", []) or []
            if ads_records:
                _step("Simpan biaya GMV ads", "running")
                try:
                    ads_obj = ParsedAdsCost(
                        bulan=periode,
                        marketplace="tiktok",
                        tipe="gmv_ads",
                        jumlah=len(ads_records),
                        total_amount=round(sum(float(a["amount"]) for a in ads_records), 2),
                        raw_detail=ads_records,
                    )
                    _, total_ads = await upsert_ads_cost(db, [ads_obj], shop_id=shop_id)
                    _step("Simpan biaya GMV ads", "ok",
                          f"GMV ads Rp {abs(total_ads):,.0f} dari {len(ads_records)} transaksi")
                except Exception as e:
                    _step("Simpan biaya GMV ads", "warning", f"GMV skip: {e}")

            return_records = getattr(client, "return_records", []) or []
            if return_records:
                _step("Simpan kerugian retur", "running")
                try:
                    ret_objs = [
                        ParsedReturn(
                            order_id=r["order_id"],
                            bulan=periode,
                            marketplace="tiktok",
                            tipe_retur=r["tipe_retur"],
                            refund_subtotal=r["refund_subtotal"],
                            fees_tetap=r["fees_tetap"],
                            settlement_retur=r["settlement_retur"],
                            kerugian_komisi=r["kerugian_komisi"],
                            kerugian_total=r["kerugian_total"],
                        )
                        for r in return_records
                        if r.get("order_id")
                    ]
                    n_ret, total_ret = await upsert_return_losses(db, ret_objs)
                    _step("Simpan kerugian retur", "ok",
                          f"{n_ret} retur, kerugian Rp {total_ret:,.0f}")
                except Exception as e:
                    _step("Simpan kerugian retur", "warning", f"Retur skip: {e}")

        _step("Deteksi fake order", "running")
        try:
            n_fake_marked = await mark_fake_orders(db, "tiktok")
            n_bridged = await propagate_fake_by_user_id(db, "tiktok")
            fake_patterns = await get_active_fake_patterns(db, "tiktok")
            df = apply_fake_flags_df(df, fake_patterns)
            n_fake_items  = int(df["is_fake_order"].sum())
            n_fake_orders = int(df.loc[df["is_fake_order"] == True, "order_id"].nunique())
            result.fake_orders = n_fake_orders
            _step(
                "Deteksi fake order",
                "ok" if n_fake_orders == 0 else "warning",
                f"{n_fake_orders} order / {n_fake_items} item fake "
                f"(pattern: {n_fake_marked}, bridge user_id: {n_bridged})",
            )
        except Exception as e:
            _step("Deteksi fake order", "warning", f"Deteksi skip: {e}")
            df["is_fake_order"] = False

        _step("Perbarui laporan profit", "running")
        try:
            bulans = sorted({
                str(b).strip()
                for b in df["bulan"].dropna().astype(str).tolist()
                if str(b).strip()
            }) or ([periode] if periode else [])

            # Rebuild dari seluruh clean_sales — bukan hanya batch saat ini.
            # Ini mencegah data lama (manual upload / sync sebelumnya) terhapus
            # saat sync incremental yang tidak punya settlement data.
            await bangun_ulang_profit_fact(db, "tiktok", bulans)
            _step("Perbarui laporan profit", "ok", f"Laporan untuk bulan: {', '.join(bulans)}")
        except Exception as e:
            _step("Perbarui laporan profit", "warning", f"Profit fact skip: {e}")

        await db.commit()
        result.success = True
        _step("Sync selesai", "ok", f"{result.records_saved} transaksi tersimpan dari TikTok API")

    except Exception as e:
        logger.exception("TikTok sync unexpected error: %s", e)
        result.error = str(e)
        _step("Error tidak terduga", "error", str(e))

    return await _finalize(db, log_row, result)


async def _finalize(
    db: AsyncSession,
    log_row: ApiSyncLog | None,
    result: SyncResult,
) -> SyncResult:
    if log_row:
        try:
            log_row.status          = "success" if result.success else "error"
            log_row.records_fetched = result.orders_fetched
            log_row.records_saved   = result.records_saved
            log_row.error_message   = result.error
            log_row.finished_at     = datetime.now(timezone.utc)
            log_row.meta            = {
                "settlements_fetched": result.settlements_fetched,
                "fake_orders": result.fake_orders,
                "steps": result.steps,
            }
            await db.commit()
        except Exception as e:
            logger.error("Failed to update api_sync_log: %s", e)

    return result


async def sync_incremental_tiktok(
    db: AsyncSession,
    shop_id: str,
) -> SyncResult:
    now = datetime.now(timezone.utc)

    token_row = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.shop_id    == shop_id,
                OAuthToken.is_active  == True,
            )
        )
    ).scalar_one_or_none()

    if not token_row:
        result = SyncResult()
        result.error = f"Token tidak ditemukan untuk shop {shop_id}"
        return result

    # Kalau belum pernah sync: ambil 90 hari ke belakang
    if token_row.last_synced_at:
        from_ts = int(token_row.last_synced_at.timestamp())
    else:
        from_ts = int((now - timedelta(days=90)).timestamp())

    to_ts = int(now.timestamp())

    logger.info(
        "Incremental sync: shop=%s from=%s to=%s",
        shop_id,
        datetime.fromtimestamp(from_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
        now.strftime("%Y-%m-%d %H:%M"),
    )

    result = await sync_tiktok_orders(db=db, shop_id=shop_id, from_ts=from_ts, to_ts=to_ts)

    if result.success:
        token_row.last_synced_at = now
        await db.commit()
        logger.info("last_synced_at updated: shop=%s ts=%s", shop_id, now.isoformat())

    return result


# Gate harian utk refresh settlement (fee/GMV/status/retur). Incremental biasa
# hanya tarik ORDER; settlement cuma ikut pada sync per-periode. Tanpa ini, fee &
# GMV ads bulan berjalan tak pernah masuk sampai user sync manual.
# The day marker also lives in push_state so a redeploy does not re-run it (services/jadwal_harian).
_last_settlement_sync_date = None


async def auto_sync_all_shops(db: AsyncSession) -> dict[str, SyncResult]:
    global _last_settlement_sync_date
    from services.jadwal_harian import sudah_hari_ini, tandai
    now = datetime.now(timezone.utc)
    today = now.date()
    do_settlement = (_last_settlement_sync_date != today
                     and not await sudah_hari_ini(db, "tiktok_settlement_harian", today))
    if not do_settlement:
        _last_settlement_sync_date = today
    cur_periode = f"{now.year:04d}-{now.month:02d}"
    prev_periode = f"{now.year - 1}-12" if now.month == 1 else f"{now.year:04d}-{now.month - 1:02d}"

    shop_ids = await get_connected_shop_ids(db)
    results: dict[str, SyncResult] = {}

    for shop_id in shop_ids:
        try:
            results[shop_id] = await sync_incremental_tiktok(db, shop_id)
            # 1×/hari: tarik settlement (periode) bulan berjalan + sebelumnya →
            # backfill fee, GMV ads, settlement_status, retur. Idempotent.
            if do_settlement:
                for periode in (cur_periode, prev_periode):
                    try:
                        await sync_tiktok_orders(db, shop_id, periode=periode)
                    except Exception as e:
                        logger.error("Settlement refresh gagal shop=%s periode=%s: %s",
                                     shop_id, periode, e)
        except Exception as e:
            logger.error("Auto sync failed for shop=%s: %s", shop_id, e)
            r = SyncResult()
            r.error = str(e)
            results[shop_id] = r

    if do_settlement and shop_ids:
        _last_settlement_sync_date = today
        await tandai(db, "tiktok_settlement_harian", today)

    return results


async def get_connected_shop_ids(db: AsyncSession) -> list[str]:
    """Return shop_id semua toko TikTok yang sudah connected dan token masih aktif.

    Urut dari yang PALING AWAL dihubungkan: banyak fitur tulis (promo, stok,
    resi, retur) memakai `shop_ids[0]` sebagai toko utama. Tanpa ORDER BY,
    urutan dari Postgres tidak dijamin — begitu ada toko kedua, fitur itu bisa
    diam-diam bekerja di toko yang salah.
    """
    now = datetime.now(timezone.utc)
    tokens = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.is_active == True,
                OAuthToken.expires_at > now,
            ).order_by(OAuthToken.created_at, OAuthToken.id)
        )
    ).scalars().all()

    return [t.shop_id for t in tokens]
