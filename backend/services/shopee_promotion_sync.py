from datetime import datetime, timedelta, timezone
from typing import Any

from config.logging_config import get_logger
from services.promotion_repo import cleanup_stale, upsert_promotion
from services.shopee_client import ShopeeClient
from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger(__name__)

WINDOW_DAYS = 30


def _dt(ts) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc) if ts else None
    except (TypeError, ValueError, OSError):
        return None


async def _flash_sales(client: ShopeeClient, now: int) -> list[dict[str, Any]]:
    out = []
    for status_type in (1, 2, 3):
        try:
            sesi = await client.get_flash_sale_list(
                status_type, now + 60, now + WINDOW_DAYS * 86400)
        except Exception as e:
            logger.warning("Shopee flash list (%s) gagal: %s", status_type, e)
            continue
        for s in sesi:
            mulai, akhir = _dt(s.get("start_time")), _dt(s.get("end_time"))
            fid = s.get("flash_sale_id")
            if not fid or not mulai or not akhir:
                continue
            jam = mulai.astimezone(timezone(timedelta(hours=7))).strftime("%d/%m %H:%M")
            out.append({
                "external_id": f"flash-{fid}", "source": "shopee", "marketplace": "shopee",
                "nama": f"Flash Sale {jam}", "tipe": "flash_sale",
                "mulai_at": mulai, "berakhir_at": akhir, "is_active": True,
                "keterangan": f"Auto-sync dari Shopee (flash_sale_id {fid})",
            })
    return out


async def _vouchers(client: ShopeeClient) -> list[dict[str, Any]]:
    out = []
    for status in ("upcoming", "ongoing"):
        try:
            data = await client.get_voucher_list(status)
        except Exception as e:
            logger.warning("Shopee voucher list (%s) gagal: %s", status, e)
            continue
        for v in (data.get("response") or {}).get("voucher_list") or []:
            mulai, akhir = _dt(v.get("start_time")), _dt(v.get("end_time"))
            vid = v.get("voucher_id")
            if not vid or not mulai or not akhir:
                continue
            # reward_type 1 = potongan Rp, 2 = persentase
            persen = v.get("percentage") if v.get("reward_type") == 2 else None
            out.append({
                "external_id": f"voucher-{vid}", "source": "shopee", "marketplace": "shopee",
                "nama": v.get("voucher_name") or f"Voucher {vid}", "tipe": "voucher",
                "diskon_pct": persen,
                "diskon_nominal": v.get("discount_amount") or None,
                "min_belanja": v.get("min_basket_price") or None,
                "kuota_penggunaan": v.get("usage_quantity") or None,
                "mulai_at": mulai, "berakhir_at": akhir, "is_active": True,
                "keterangan": f"Auto-sync dari Shopee (voucher {v.get('voucher_code') or vid})",
            })
    return out


async def _addon_deals(client: ShopeeClient) -> list[dict[str, Any]]:
    out = []
    for status in ("ongoing", "upcoming"):
        try:
            data = await client.get_addon_deal_list(status)
        except Exception as e:
            logger.warning("Shopee addon list (%s) gagal: %s", status, e)
            continue
        for d in (data.get("response") or {}).get("add_on_deal_list") or []:
            mulai, akhir = _dt(d.get("start_time")), _dt(d.get("end_time"))
            did = d.get("add_on_deal_id")
            if not did or not mulai or not akhir:
                continue
            out.append({
                "external_id": f"addon-{did}", "source": "shopee", "marketplace": "shopee",
                "nama": d.get("add_on_deal_name") or f"Add-on {did}", "tipe": "campaign",
                "mulai_at": mulai, "berakhir_at": akhir, "is_active": True,
                "keterangan": f"Auto-sync dari Shopee (add-on deal {did})",
            })
    return out


async def sync_shopee_promotions(db: AsyncSession, shop_id: str) -> dict[str, Any]:
    now = int(datetime.now(timezone.utc).timestamp())
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        promos = (await _flash_sales(client, now)
                  + await _vouchers(client)
                  + await _addon_deals(client))

    inserted = updated = 0
    for p in promos:
        hasil = await upsert_promotion(db, p)
        inserted += hasil == "inserted"
        updated += hasil == "updated"
    dihapus = await cleanup_stale(db, "shopee")
    await db.commit()

    logger.info("Shopee promo sync: +%d ~%d -%d", inserted, updated, dihapus)
    return {"ditemukan": len(promos), "inserted": inserted,
            "updated": updated, "stale_dihapus": dihapus}
