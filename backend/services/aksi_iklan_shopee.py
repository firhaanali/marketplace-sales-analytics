"""Proposal: pause a Shopee product-ads campaign that loses money, executed after one approval tap.

Used while IKLAN_OTOMATIS_AKTIF is off: the daily ads plan already says which campaigns to pause, and
instead of only reporting that, each one becomes a Telegram proposal. The executor re-runs the plan and
only pauses a campaign that is STILL judged a pause; the payload carries ids only, never the verdict.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from services import aksi_usulan as au

logger = get_logger(__name__)

JENIS = "jeda_iklan_shopee"
TTL_MENIT = 12 * 60
HARI_TOLAK = 7


def ringkasan(aksi: dict) -> str:
    return (f"Jeda iklan Shopee \"{(aksi.get('nama') or '')[:50]}\": {aksi.get('alasan')}. "
            "Menjeda hanya menghentikan belanja iklan; bisa dinyalakan lagi di Seller Center.")


async def _rencana(db: AsyncSession, shop_id: str) -> dict:
    from api.shopee_write import ads_rencana
    return await ads_rencana(shop_id=shop_id, days=7, budget_harian=settings.IKLAN_BUDGET_HARIAN_SHOPEE, db=db)


async def usulkan(db: AsyncSession, shop_id: str, rencana: dict) -> list[dict]:
    dibuat = []
    for a in rencana.get("aksi") or []:
        if a.get("aksi") != "jeda" or not a.get("campaign_id"):
            continue
        cid = str(a["campaign_id"])
        if await au.baru_ditolak(db, JENIS, "campaign_id", cid, HARI_TOLAK):
            continue
        teks = ringkasan(a)
        uid = await au.buat_usulan(db, jenis=JENIS, payload={"campaign_id": cid, "shop_id": shop_id},
                                   ringkasan=teks, marketplace="shopee", shop_id=shop_id, ttl_menit=TTL_MENIT)
        if uid is None:
            continue    # identical proposal still pending
        from datetime import datetime, timedelta, timezone
        dibuat.append({"id": uid, "jenis": JENIS, "marketplace": "shopee", "ringkasan": teks,
                       "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=TTL_MENIT)})
    return dibuat


async def eksekutor(db: AsyncSession, usulan: dict) -> dict:
    from services.audit_service import log_action
    from services.iklan_otomatis import _jeda
    from services.shopee_client import ShopeeClient

    p = usulan["payload"]
    cid, shop_id = str(p.get("campaign_id") or ""), p.get("shop_id") or usulan.get("shop_id")
    if not cid or not shop_id:
        raise RuntimeError("payload tanpa campaign_id/shop_id, usulan tidak sah")
    r = await _rencana(db, shop_id)
    if r.get("status") != "ok":
        raise RuntimeError("rencana iklan tidak terbaca, tidak ada yang dijeda")
    masih = [a for a in r["rencana"]["aksi"] if str(a.get("campaign_id")) == cid and a["aksi"] == "jeda"]
    if not masih:
        raise RuntimeError("gerbang ditolak: kampanye ini sudah tidak dinilai perlu dijeda")
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        hasil = await _jeda(client, int(cid))
    await log_action(db, user=None, action="SHOPEE_IKLAN_JEDA", resource_type="shopee_iklan", resource_id=cid,
                     detail={"via": f"telegram:usulan-{usulan['id']}", "alasan": masih[0].get("alasan"), **hasil},
                     ip_address=f"telegram:usulan-{usulan['id']}")
    await db.commit()
    if hasil.get("galat"):
        raise RuntimeError(f"Shopee menolak: {hasil['galat'][:150]}")
    return {"campaign_id": cid, "terverifikasi": bool(hasil.get("berhasil")), "status": hasil.get("status")}


au.EKSEKUTOR[JENIS] = eksekutor
