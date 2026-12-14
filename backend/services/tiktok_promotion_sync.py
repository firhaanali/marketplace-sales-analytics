from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ApiSyncLog, Promotion
from services.promotion_repo import cleanup_stale, upsert_promotion
from services.tiktok_client import TikTokClient, TikTokPromotion

logger = get_logger(__name__)


# ── Promotion type mapping ───────────────────────────────────────────────────
# Mapping berdasarkan field `activity_type` aktual dari TikTok API
# (lihat diagnostic sync_log id=93).
TIKTOK_TYPE_MAP = {
    "FLASHSALE":       "flash_sale",
    "FLASH_SALE":      "flash_sale",
    "FIXED_PRICE":     "diskon",   # promo "harga tetap" per produk
    "FIX_PRICE":       "diskon",
    "DIRECT_DISCOUNT": "diskon",
    "PRICE_DISCOUNT":  "diskon",
    "PERCENTAGE_OFF":  "diskon",
    "COUPON":          "voucher",
    "VOUCHER":         "voucher",
    "SHOP_VOUCHER":    "voucher",
    "MARKETPLACE":     "campaign",
    "CAMPAIGN":        "campaign",
}

# Promo yang sudah berakhir lebih lama dari window ini dianggap noise dan
# tidak disimpan / dibersihkan dari DB saat sync.
STALE_PROMO_WINDOW_DAYS = 7

# Pencarian UPCOMING ikut mengembalikan aktivitas yang sudah dimatikan (mis.
# program SmartAuto yang dikeluarkan seller). Statusnya tertulis di respons;
# tanpa ini semuanya tersimpan "aktif" dan harganya ikut menimpa harga berlaku.
STATUS_TIDAK_BERLAKU = {"DEACTIVATED", "EXPIRED", "ENDED", "DELETED"}


def _ts_to_dt(ts: int) -> datetime | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _map_type(raw_type: str) -> str:
    return TIKTOK_TYPE_MAP.get((raw_type or "").upper(), "campaign")


def _promo_to_dict(p: TikTokPromotion) -> dict[str, Any] | None:
    mulai    = _ts_to_dt(p.begin_time)
    berakhir = _ts_to_dt(p.end_time)
    if not p.external_id or not mulai or not berakhir:
        return None

    stale_cutoff = datetime.now(timezone.utc) - timedelta(days=STALE_PROMO_WINDOW_DAYS)
    if berakhir < stale_cutoff:
        return None

    return {
        "external_id":    p.external_id,
        "source":         "tiktok",
        "marketplace":    "tiktok",
        "nama":           p.title or f"TikTok {p.promotion_type or 'Promo'} {p.external_id}",
        "tipe":           _map_type(p.promotion_type),
        "diskon_pct":     p.discount_pct,
        "diskon_nominal": p.discount_amount,
        "min_belanja":    p.min_spend,
        "kuota_penggunaan": p.quota,
        "mulai_at":       mulai,
        "berakhir_at":    berakhir,
        "is_active":      (p.status or "").upper() not in STATUS_TIDAK_BERLAKU,
        "keterangan":     f"Auto-sync dari TikTok ({p.promotion_type or 'unknown'} / {p.status or '-'})",
    }


async def sync_tiktok_promotions(db: AsyncSession, shop_id: str) -> dict[str, Any]:
    log_row = ApiSyncLog(
        marketplace = "tiktok",
        shop_id     = shop_id,
        sync_type   = "promotions",
        status      = "running",
    )
    db.add(log_row)
    await db.commit()

    fetched = 0
    inserted = 0
    updated  = 0
    skipped  = 0
    deleted_stale = 0
    vouchers_dimatikan = 0
    diagnostic: dict[str, Any] = {}

    by_source = {"activities": 0, "vouchers": 0, "campaigns": 0}
    products_synced_count = 0
    products_total_items = 0

    try:
        deleted_stale = await cleanup_stale(db, 'tiktok', STALE_PROMO_WINDOW_DAYS)
        await db.commit()

        client = await TikTokClient.from_db(db, shop_id)
        await db.commit()

        upserted_activity_ids: set[str] = set()
        # Voucher dilacak terpisah: daftar produknya diambil lewat endpoint lain
        # (coupons/{id}) dan bentuk simpanannya pun beda — potongan Rupiah per
        # produk, bukan harga akhir per SKU.
        upserted_voucher_ids: set[str] = set()

        async def _consume(it, source: str, collect_ids: bool = False):
            nonlocal fetched, inserted, updated, skipped
            try:
                async for promo in it:
                    fetched += 1
                    by_source[source] += 1
                    data = _promo_to_dict(promo)
                    if data is None:
                        skipped += 1
                        continue
                    outcome = await upsert_promotion(db, data)
                    if outcome == "inserted":
                        inserted += 1
                    else:
                        updated += 1
                    if collect_ids and data.get("external_id"):
                        upserted_activity_ids.add(data["external_id"])
                    if source == "vouchers" and data.get("external_id"):
                        upserted_voucher_ids.add(data["external_id"])
            except Exception as e:
                logger.warning(
                    "TikTok promo sync sumber '%s' gagal: %s (sumber lain tetap jalan)",
                    source, str(e)[:200],
                )

        async with client:
            await _consume(client.iter_promotions(), "activities", collect_ids=True)
            await _consume(client.iter_vouchers(), "vouchers")
            # Voucher yang dimatikan di TikTok (DEACTIVATED) tidak muncul lagi di
            # pencarian ONGOING, jadi tanpa langkah ini baris lokalnya tetap
            # "aktif" selamanya: 83 dari 90 voucher tercatat aktif padahal sudah
            # mati, dan halaman harga memperingatkan potongan yang tak berlaku.
            # Hanya dijalankan bila SEMUA pencarian berhasil dan tidak ada yang
            # terpotong 1 halaman penuh. Nol voucher tetap sah (semua sudah
            # mati) selama pencariannya utuh — dulu set kosong melewatkan langkah
            # ini sehingga voucher terakhir yang mati tetap "aktif".
            vdiag = getattr(client, "voucher_diag", {}) or {}
            voucher_utuh = (vdiag.get("endpoint_used") is not None
                            and not vdiag.get("errors")
                            and not vdiag.get("terpotong"))
            if voucher_utuh:
                res = await db.execute(
                    update(Promotion)
                    .where(Promotion.marketplace == "tiktok",
                           Promotion.source == "tiktok",
                           Promotion.tipe == "voucher",
                           Promotion.is_active == True,  # noqa: E712
                           Promotion.external_id.isnot(None),
                           Promotion.external_id.notin_(list(upserted_voucher_ids)))
                    .values(is_active=False)
                )
                vouchers_dimatikan = res.rowcount or 0
                logger.info("Voucher TikTok dinonaktifkan lokal (tak lagi berjalan): %d", vouchers_dimatikan)
            await _consume(client.iter_campaigns(), "campaigns")

            await db.commit()

            # 4) Fetch products per active activity yang baru saja di-upsert.
            # Filter ke yg masih active (berakhir_at >= now) supaya tidak
            # buang request budget ke promo yg sudah lewat.
            now = datetime.now(timezone.utc)
            active_promo_rows = (await db.execute(
                select(Promotion.id, Promotion.external_id)
                .where(Promotion.marketplace == "tiktok")
                .where(Promotion.source == "tiktok")
                .where(Promotion.is_active == True)  # noqa: E712
                .where(Promotion.berakhir_at >= now)
                .where(Promotion.external_id.in_(upserted_activity_ids) if upserted_activity_ids else False)  # type: ignore
            )).all() if upserted_activity_ids else []

            for promo_row in active_promo_rows:
                try:
                    products: list[dict] = []
                    async for item in client.iter_promotion_products(promo_row.external_id):
                        # Struktur TikTok response (verified 2026-06-01):
                        # parent = PRODUCT, child `skus[]` = SKU variants
                        # Tiap SKU variant punya activity_price sendiri.
                        skus = item.get("skus") or []
                        products.append({
                            "tiktok_product_id": str(item.get("id") or ""),
                            "activity_price": item.get("activity_price"),
                            "quantity_limit": item.get("quantity_limit"),
                            "quantity_per_user": item.get("quantity_per_user"),
                            "skus": [
                                {
                                    "tiktok_sku_id": str(s.get("id") or ""),
                                    "activity_price": s.get("activity_price"),
                                    "quantity_limit": s.get("quantity_limit"),
                                    "quantity_per_user": s.get("quantity_per_user"),
                                }
                                for s in skus if isinstance(s, dict)
                            ],
                        })
                    await db.execute(
                        update(Promotion)
                        .where(Promotion.id == promo_row.id)
                        .values(
                            synced_products=products,
                            synced_products_at=now,
                        )
                    )
                    products_synced_count += 1
                    products_total_items += len(products)
                except Exception as e:
                    logger.warning(
                        "Fetch products gagal untuk activity %s: %s",
                        promo_row.external_id, str(e)[:200],
                    )

            # 5) Daftar produk per voucher. Voucher SmartAuto buatan TikTok
            # memotong harga produk tertentu tanpa terlihat di mana pun; tanpa
            # langkah ini penilaian untung-rugi memakai harga listing yang
            # sudah tidak berlaku.
            voucher_rows = (await db.execute(
                select(Promotion.id, Promotion.external_id, Promotion.diskon_nominal)
                .where(Promotion.marketplace == "tiktok")
                .where(Promotion.source == "tiktok")
                .where(Promotion.is_active == True)  # noqa: E712
                .where(Promotion.berakhir_at >= now)
                .where(Promotion.external_id.in_(upserted_voucher_ids))
            )).all() if upserted_voucher_ids else []

            for v in voucher_rows:
                try:
                    cp = await client.get_coupon(v.external_id)
                    potongan = float(v.diskon_nominal or 0)
                    produk = [
                        {"tiktok_product_id": str(pid), "potongan": potongan}
                        for pid in (cp.get("product_ids") or [])
                    ]
                    if not produk:
                        continue
                    await db.execute(
                        update(Promotion)
                        .where(Promotion.id == v.id)
                        .values(synced_products=produk, synced_products_at=now)
                    )
                    products_synced_count += 1
                    products_total_items += len(produk)
                except Exception as e:
                    logger.warning("Fetch produk voucher %s gagal: %s",
                                   v.external_id, str(e)[:200])

            await db.commit()

            diagnostic = {
                "activities": getattr(client, "promo_diag", {}) or {},
                "vouchers":   getattr(client, "voucher_diag", {}) or {},
                "campaigns":  getattr(client, "campaign_diag", {}) or {},
                "products":   {
                    "promos_synced":  products_synced_count,
                    "total_items":    products_total_items,
                    "last_diag":      getattr(client, "product_diag", {}) or {},
                },
                "by_source":  by_source,
            }

        await db.commit()

        log_row.status = "success"
        log_row.finished_at = datetime.now(timezone.utc)
        log_row.records_fetched = fetched
        log_row.records_saved   = inserted + updated
        log_row.meta = {
            "inserted":      inserted,
            "updated":       updated,
            "skipped":       skipped,
            "deleted_stale": deleted_stale,
            "vouchers_dimatikan": vouchers_dimatikan,
            "by_source":     by_source,
            "diagnostic":    diagnostic,
        }
        await db.commit()

        logger.info(
            "TikTok promo sync OK: shop=%s fetched=%d (act=%d, vou=%d, cam=%d) "
            "inserted=%d updated=%d skipped=%d deleted_stale=%d",
            shop_id, fetched,
            by_source["activities"], by_source["vouchers"], by_source["campaigns"],
            inserted, updated, skipped, deleted_stale,
        )

        return {
            "ok":            True,
            "fetched":       fetched,
            "inserted":      inserted,
            "updated":       updated,
            "skipped":       skipped,
            "deleted_stale": deleted_stale,
            "by_source":     by_source,
            "diagnostic":    diagnostic,
        }

    except Exception as e:
        await db.rollback()
        log_row.status = "error"
        log_row.finished_at = datetime.now(timezone.utc)
        log_row.error_message = str(e)[:1000]
        log_row.meta = {"diagnostic": diagnostic}
        try:
            await db.commit()
        except Exception:
            await db.rollback()
        logger.exception("TikTok promo sync gagal: shop=%s", shop_id)
        raise
