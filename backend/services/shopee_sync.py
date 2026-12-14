from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ApiSyncLog, OAuthToken
from repositories.clean_sales_repo import upsert_clean_sales
from repositories.ads_cost_repo import upsert_ads_cost
from services.key_helpers import (address_key as canonical_address_key,
                                 phone_key as canonical_phone_key,
                                 recipient_key as canonical_recipient_key)
from services.rincian_biaya import komisi_shopee, bagi, dari_shopee
from services.parsers.tiktok_parser import ParsedAdsCost
from services.profit_fact import bangun_ulang as bangun_ulang_profit_fact
from repositories.fake_account_repo import (
    apply_fake_flags_df,
    mark_fake_orders,
    get_active_fake_patterns,
)
from services.hpp_lookup import get_hpp_bulk
from services.joiner import join_with_hpp
from services.calculator import calculate_profit
from services.shopee_client import ShopeeClient, ShopeeOrder, ShopeePayment
from services.pipeline.utils import clean_str

import pandas as pd
from services.hpp_lookup import tanggal_hpp

logger = get_logger(__name__)


SHOPEE_STATUS_MAP = {
    "UNPAID":            "pending",
    "READY_TO_SHIP":     "diproses",
    "RETRY_SHIP":        "diproses",
    "SHIPPED":           "dikirim",
    "TO_CONFIRM_RECEIVE":"dikirim",
    "IN_CANCEL":         "dibatalkan",
    "CANCELLED":         "dibatalkan",
    "COMPLETED":         "selesai",
    "INVOICE_PENDING":   "diproses",
}


_STATUS_ADA_RESI = {"PROCESSED", "SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED", "TO_RETURN"}

# No. resi Shopee diambil SATU panggilan per pesanan. Sync berjalan tiap 2 jam
# atas seluruh bulan berjalan, jadi kekurangan terisi bertahap tanpa menghabiskan
# kuota API dalam satu putaran (mis. saat sync pertama sebulan penuh).
MAKS_RESI_PER_SYNC = 150


async def _ambil_resi_kurang(db: AsyncSession, client: ShopeeClient,
                             orders: list[ShopeeOrder]) -> dict[str, str]:
    """No. resi untuk pesanan yang sudah dikirim tapi resinya belum tersimpan.

    Yang sudah punya resi di DB dilewati — resi tidak berubah setelah terbit,
    dan upsert mempertahankan nilai lama (COALESCE).
    """
    kandidat = [o.order_sn for o in orders
                if (o.order_status or "").upper() in _STATUS_ADA_RESI]
    if not kandidat:
        return {}
    from models.models import CleanSales
    try:
        # Savepoint: log sync baru di-flush, belum di-commit — kegagalan di
        # sini tidak boleh membatalkan transaksi sync.
        async with db.begin_nested():
            sudah = set((await db.execute(
                select(CleanSales.order_id).where(
                    CleanSales.order_id.in_(kandidat),
                    CleanSales.tracking_id.isnot(None),
                    CleanSales.tracking_id != "",
                ).distinct()
            )).scalars().all())
    except Exception as e:
        logger.warning("Cek resi tersimpan gagal, lewati pengambilan resi: %s", str(e)[:120])
        return {}
    resi: dict[str, str] = {}
    for sn in [k for k in kandidat if k not in sudah][:MAKS_RESI_PER_SYNC]:
        try:
            r = await client.get_tracking_number(sn)
        except Exception as e:
            logger.warning("Resi Shopee %s gagal: %s", sn, str(e)[:120])
            continue
        if r:
            resi[sn] = r
    return resi


def _map_status(s: str) -> str:
    return SHOPEE_STATUS_MAP.get((s or "").upper(), (s or "").lower())


def _ts_to_dt(ts: int | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _bulan(ts: int | None) -> str | None:
    """Month in WIB, like Seller Center and the manual upload (the UTC month moved early-1st orders back a month)."""
    dt = _ts_to_dt(ts)
    return dt.astimezone(timezone(timedelta(hours=7))).strftime("%Y-%m") if dt else None


def _phone_key(phone: str | None) -> str | None:
    """Hash kanonik (services/key_helpers) — dulu nomor HP disimpan MENTAH di kolom
    kunci dan ikut tampil di halaman COD (audit U17/P4), serta tak cocok dengan
    kunci sumber lain yang sudah di-hash."""
    return canonical_phone_key(phone)


def _address_key(o: ShopeeOrder) -> str | None:
    return canonical_address_key(province=o.province, city=o.city, district=o.district,
                                 detail_address=o.full_address)


@dataclass
class SyncResult:
    success:             bool = False
    orders_fetched:      int  = 0
    payments_fetched:    int  = 0
    records_saved:       int  = 0
    fake_orders:         int  = 0
    error:               str  = ""
    steps: list[dict] = field(default_factory=list)


async def sync_shopee_orders(
    db:       AsyncSession,
    shop_id:  str,
    periode:  str,
) -> SyncResult:
    result  = SyncResult()
    log_row: ApiSyncLog | None = None
    steps: list[dict] = []

    def _step(nama: str, status: str, detail: str = ""):
        entry = {"nama": nama, "status": status, "detail": detail}
        steps.append(entry)
        result.steps = steps
        logger.info("[shopee-sync] %s | %s | %s", nama, status, detail)

    try:
        log_row = ApiSyncLog(
            marketplace     = "shopee",
            shop_id         = shop_id,
            sync_type       = "full",
            status          = "running",
            periode         = periode,
        )
        db.add(log_row)
        await db.flush()

        _step("Mengambil order", "running")
        token_row = (
            await db.execute(
                select(OAuthToken).where(
                    OAuthToken.marketplace == "shopee",
                    OAuthToken.shop_id == shop_id,
                    OAuthToken.is_active == True,
                )
            )
        ).scalar_one_or_none()

        if not token_row:
            raise ValueError(f"Token Shopee tidak ditemukan untuk shop_id={shop_id}")

        client = ShopeeClient(
            shop_id=int(shop_id),
            access_token=token_row.access_token,
        )

        # Fetch order+payment memakan menit. Transaksi yang terbuka (log_row, token) memegang
        # satu koneksi; Neon menutup koneksi diam sehingga HPP lookup/upsert gagal
        # "connection is closed" pada bulan besar. Commit melepas koneksi sebelum & sesudah
        # tiap query DB di tengah fetch; query berikutnya mengambil koneksi segar (pre_ping).
        await db.commit()

        async with client:
            orders = await client.fetch_all_orders(periode)
            result.orders_fetched = len(orders)
            _step("Mengambil order", "ok", f"{len(orders)} order ditemukan")

            try:
                resi_map = await _ambil_resi_kurang(db, client, orders)
                await db.commit()
                if resi_map:
                    _step("Mengambil no. resi", "ok", f"{len(resi_map)} resi baru")
            except Exception as e:
                resi_map = {}
                _step("Mengambil no. resi", "warning", f"Skip: {str(e)[:120]}")

            _step("Mengambil settlement/payment", "running")
            payments = await client.fetch_all_payments(periode)
            result.payments_fetched = len(payments)
            _step("Mengambil settlement/payment", "ok", f"{len(payments)} payment ditemukan")

            _step("Mengambil biaya iklan", "running")
            try:
                ads_days = await client.fetch_all_ads(periode)
                _step("Mengambil biaya iklan", "ok", f"{len(ads_days)} hari iklan")
            except Exception as e:
                ads_days = []
                _step("Mengambil biaya iklan", "warning", f"Skip: {str(e)[:120]}")

        if not orders:
            _step("Tidak ada data", "warning", f"Tidak ada order Shopee untuk bulan {periode}")
            result.success = True
            return await _finalize(db, log_row, result)

        payment_map: dict[str, ShopeePayment] = {}
        for p in payments:
            if p.order_sn not in payment_map:
                payment_map[p.order_sn] = p

        _step("Membangun dataset", "running")

        rows = []
        for order in orders:
            order_id     = order.order_sn
            order_status = _map_status(order.order_status)
            # paid_time fallback ke create_time (sama spt bulan) — tanpa ini Shopee
            # paid_time NULL kalau pay_time kosong → hilang dari analitik rolling-window.
            pay_dt       = _ts_to_dt(order.pay_time) or _ts_to_dt(order.create_time)
            bulan        = _bulan(order.pay_time) or _bulan(order.create_time) or periode
            payment      = payment_map.get(order_id)

            item_net_sales = []
            for item in order.items:
                net = float(item.deal_price) * int(item.quantity)
                item_net_sales.append(net)
            total_ns = sum(item_net_sales) or 1.0

            total_fees_order   = 0.0
            settlement_order   = 0.0
            platform_disc_order = float(order.platform_voucher or 0)
            platform_comm_order = 0.0
            affiliate_comm_order = 0.0

            if payment:
                settlement_order     = float(payment.amount)
                # Dulu: biaya administrasi (commission_fee) masuk komisi affiliate, dan
                # kunci `transaction_fee`/`ams_commission_fee` tidak ada di balasan nyata
                # → transaksi & AMS selalu 0 (audit U4).
                platform_comm_order, affiliate_comm_order = komisi_shopee(
                    (payment.raw or {}).get("order_income") or {})
                # total_fees = SEMUA potongan nyata, di-anchor ke escrow_amount (uang yg
                # benar2 diterima seller). Field fee di get_escrow_detail tak lengkap
                # (voucher seller, koin/cashback, dll tak ke-capture) → selisih net_sales
                # vs settlement = total potongan sebenarnya. platform/affiliate_commission
                # tetap jadi rincian parsial. Kurangi platform_disc krn calculate_profit
                # hitung laba_kotor = net_sales + platform_disc + total_fees; supaya
                # laba_kotor == settlement (uang diterima), platform_disc harus dikurangi.
                if settlement_order > 0 and total_ns > 0:
                    total_fees_order = settlement_order - total_ns - platform_disc_order
                else:
                    total_fees_order = platform_comm_order + affiliate_comm_order
            rincian_order = (dari_shopee((payment.raw or {}).get("order_income") or {}, total_ns, settlement_order)
                             if payment and settlement_order > 0 else None)

            for idx, item in enumerate(order.items):
                item_ns   = item_net_sales[idx]
                weight    = item_ns / total_ns if total_ns > 0 else (1.0 / len(order.items))
                key       = f"{order_id}_{item.item_id}_{item.model_id}"

                rows.append({
                    "order_item_key":      key,
                    "order_id":            order_id,
                    "seller_sku":          clean_str(item.seller_sku) or f"shopee_{item.item_id}",
                    "variation":           clean_str(item.variation) or None,
                    "product_name":        clean_str(item.item_name) or None,
                    "quantity":            item.quantity,
                    "marketplace":         "shopee",
                    "bulan":               bulan,
                    "order_status":        order_status,
                    "order_substatus":     "",
                    "buyer_username":      order.buyer_username or "",
                    "payment_method":      order.payment_method or "",
                    # Settlement status: 'dibatalkan' kalau order batal (barang balik,
                    # no money), 'lunas' kalau escrow released (ada di payment_map),
                    # default 'belum_turun' kalau order belum settle
                    "settlement_status":   (
                        "dibatalkan"
                        if ("batal" in (order_status or "").lower() or "cancel" in (order_status or "").lower())
                        else ("lunas" if payment else "belum_turun")
                    ),
                    "net_sales":           round(item_ns, 2),
                    "total_fees":          round(total_fees_order * weight, 2),
                    "platform_commission": round(platform_comm_order * weight, 2),
                    "affiliate_commission":round(affiliate_comm_order * weight, 2),
                    "platform_discounts":  round(platform_disc_order * weight, 2),
                    "settlement_amount":   round(settlement_order * weight, 2),
                    "rincian_biaya":       bagi(rincian_order, weight),
                    "handling_fee":        0.0,
                    "paid_time":           pay_dt,
                    "settled_time":        _ts_to_dt(payment.completion_time) if payment else None,
                    # Shipping / address for COD risk. Nilai kosong (None) tidak
                    # menimpa hasil upload manual — upsert memakai COALESCE.
                    "tracking_id":         resi_map.get(order_id),
                    "shipping_provider_name": order.shipping_carrier or None,
                    "delivery_option":     None,
                    "shipped_time":        _ts_to_dt(order.pickup_done_time),
                    # TENGGAT kirim. Shopee menamainya `ship_by_date` di detail
                    # pesanan; nama cadangan ikut dibaca karena belum
                    # diverifikasi pada toko ini — kalau tidak ada, kolomnya
                    # tetap kosong dan tidak merusak apa pun. 173 dari 174
                    # pesanan tertunda saat ini TikTok, jadi ini untuk nanti
                    # saat 8 listing Shopee baru mulai jalan.
                    "shipping_due_time":   _ts_to_dt(
                        (order.raw or {}).get("ship_by_date")
                        or (order.raw or {}).get("shipping_deadline")),
                    "cancel_by":           order.cancel_by or None,
                    "cancel_reason":       order.cancel_reason or None,
                    "recipient_name":      order.recipient_name or None,
                    "recipient_phone":     order.recipient_phone or None,
                    "province":            order.province or None,
                    "city":                order.city or None,
                    "district":            order.district or None,
                    "village":             None,
                    "detail_address":      order.full_address or None,
                    "address_key":         _address_key(order),
                    "phone_key":           _phone_key(order.recipient_phone),
                    "recipient_key":       canonical_recipient_key(order.recipient_name),
                })

        df = pd.DataFrame(rows)
        _step("Membangun dataset", "ok", f"{len(df)} baris dari {result.orders_fetched} order")

        if df.empty:
            result.success = True
            return await _finalize(db, log_row, result)

        _step("Lookup HPP", "running")
        try:
            sku_tanggal = [
                (row["seller_sku"], tanggal_hpp(row["paid_time"]))
                for _, row in df.iterrows()
                if pd.notna(row.get("paid_time"))
            ]
            hpp_map = await get_hpp_bulk(db, sku_tanggal, marketplace="shopee")
            df = join_with_hpp(df, hpp_map)
            n_with_hpp = int(df.get("hpp_tersedia", pd.Series(dtype=bool)).sum())
            _step("Lookup HPP", "ok" if n_with_hpp > 0 else "warning",
                  f"{n_with_hpp}/{len(df)} baris punya HPP")
        except Exception as e:
            _step("Lookup HPP", "warning", f"HPP lookup skip: {e}")
            df["hpp_per_unit"] = None
            df["hpp_tersedia"] = False

        _step("Hitung profit", "running")
        try:
            df = calculate_profit(df)
            _step("Hitung profit", "ok")
        except Exception as e:
            _step("Hitung profit", "warning", f"Profit calc skip: {e}")

        _step("Simpan ke database", "running")
        await upsert_clean_sales(db, df, shop_id=shop_id)
        result.records_saved = len(df)
        _step("Simpan ke database", "ok", f"{result.records_saved} baris upserted")

        _step("Deteksi fake order", "running")
        try:
            n_fake_marked = await mark_fake_orders(db, "shopee")
            fake_patterns = await get_active_fake_patterns(db, "shopee")
            df = apply_fake_flags_df(df, fake_patterns)
            n_fake_orders = int(df.loc[df["is_fake_order"] == True, "order_id"].nunique())
            result.fake_orders = n_fake_orders
            _step(
                "Deteksi fake order",
                "ok" if n_fake_orders == 0 else "warning",
                f"{n_fake_orders} fake order (DB updated: {n_fake_marked} row)",
            )
        except Exception as e:
            _step("Deteksi fake order", "warning", f"Skip: {e}")
            df["is_fake_order"] = False

        _step("Perbarui laporan profit", "running")
        try:
            bulans = sorted({
                str(b).strip()
                for b in df["bulan"].dropna().astype(str).tolist()
                if str(b).strip()
            }) or [periode]
            # Dari SELURUH clean_sales bulan itu, bukan batch ini (audit U1).
            await bangun_ulang_profit_fact(db, "shopee", bulans)
            _step("Perbarui laporan profit", "ok", f"Bulan: {', '.join(bulans)}")
        except Exception as e:
            _step("Perbarui laporan profit", "warning", f"Skip: {e}")

        if ads_days:
            _step("Simpan biaya iklan", "running")
            try:
                total_exp = round(sum(float(d.get("expense", 0) or 0) for d in ads_days), 2)
                ads_obj = ParsedAdsCost(
                    bulan=periode, marketplace="shopee", tipe="gmv_ads",
                    jumlah=len(ads_days), total_amount=-total_exp,  # negatif (konvensi biaya)
                    # Simpan semua field harian (terverifikasi 2026-11-04: impression, clicks, ctr, *_order,
                    # *_gmv, *_roas, expense, ...) — dulu hanya date+expense sehingga ROAS tak bisa dihitung.
                    raw_detail=[d for d in ads_days if isinstance(d, dict)],
                )
                await upsert_ads_cost(db, [ads_obj], shop_id=shop_id)
                _step("Simpan biaya iklan", "ok", f"Iklan Rp {total_exp:,.0f} ({len(ads_days)} hari)")
            except Exception as e:
                _step("Simpan biaya iklan", "warning", f"Skip: {str(e)[:120]}")

        await db.commit()
        result.success = True
        _step("Sync selesai", "ok", f"{result.records_saved} transaksi tersimpan dari Shopee API")

    except Exception as e:
        logger.exception("Shopee sync error: %s", e)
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
                "payments_fetched": result.payments_fetched,
                "fake_orders":      result.fake_orders,
                "steps":            result.steps,
            }
            await db.commit()
        except Exception as e:
            logger.error("Failed to update api_sync_log: %s", e)
    return result


async def get_connected_shop_ids(db: AsyncSession) -> list[str]:
    now = datetime.now(timezone.utc)
    tokens = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "shopee",
                OAuthToken.is_active == True,
                OAuthToken.expires_at > now,
            ).order_by(OAuthToken.created_at, OAuthToken.id)
        )
    ).scalars().all()
    return [t.shop_id for t in tokens]


async def sync_incremental_shopee(db: AsyncSession, shop_id: str):
    """
    Incremental sync Shopee: sync bulan sekarang + bulan sebelumnya
    (untuk catch order yg paid_time spans antar bulan).

    Shopee tidak punya konsep 'last_synced_at' single timestamp seperti
    TikTok karena API filter by periode bulan. Jadi kita selalu refresh
    current month + previous month → upsert idempotent, tidak duplicate.
    """
    now = datetime.now(timezone.utc)
    current_periode = f"{now.year:04d}-{now.month:02d}"

    if now.month == 1:
        prev_periode = f"{now.year - 1}-12"
    else:
        prev_periode = f"{now.year:04d}-{now.month - 1:02d}"

    results = []
    for periode in [current_periode, prev_periode]:
        try:
            result = await sync_shopee_orders(db, shop_id, periode)
            results.append({"periode": periode, "saved": result.records_saved, "success": result.success})
        except Exception as e:
            results.append({"periode": periode, "error": str(e)[:200]})
    return results


async def sync_full_history_shopee(db: AsyncSession, shop_id: str, year: int | None = None):
    """
    Refresh SEMUA bulan tahun berjalan (Jan → bulan ini). Incremental biasa cuma
    2 bulan terakhir → bulan lama tak pernah di-refresh, padahal late settlement /
    retur bisa mendarat di bulan lama & bikin dashboard drift. Dipanggil 1×/hari
    lewat gate di auto_sync_all_shopee_shops. Upsert idempotent → tak dobel.
    """
    now = datetime.now(timezone.utc)
    year = year or now.year
    results = []
    # Terbaru dulu: satu bulan riwayat ±10 menit, jadi urutan Jan→sekarang membuat
    # pesanan bulan berjalan baru tersegarkan setelah ±2 jam.
    for m in range(now.month if year == now.year else 12, 0, -1):
        periode = f"{year:04d}-{m:02d}"
        try:
            r = await sync_shopee_orders(db, shop_id, periode)
            results.append({"periode": periode, "saved": r.records_saved, "success": r.success})
        except Exception as e:
            results.append({"periode": periode, "error": str(e)[:200]})
    return results


# Gate harian utk full-history sync (cegah drift bulan lama tanpa beban tiap 2 jam).
# The day marker also lives in push_state so a redeploy does not re-run it (services/jadwal_harian).
_last_full_sync_date = None


async def auto_sync_all_shopee_shops(db: AsyncSession):
    global _last_full_sync_date
    from services.jadwal_harian import sudah_hari_ini, tandai
    today = datetime.now(timezone.utc).date()
    do_full = _last_full_sync_date != today and not await sudah_hari_ini(db, "shopee_riwayat_penuh", today)
    if not do_full:
        _last_full_sync_date = today

    shop_ids = await get_connected_shop_ids(db)
    results = {}
    for shop_id in shop_ids:
        try:
            if do_full:
                results[shop_id] = await sync_full_history_shopee(db, shop_id)
            else:
                results[shop_id] = await sync_incremental_shopee(db, shop_id)
        except Exception as e:
            results[shop_id] = {"error": str(e)[:200]}

    if do_full and shop_ids:
        _last_full_sync_date = today
        await tandai(db, "shopee_riwayat_penuh", today)
    return results
