"""
OAuth app Shopee KEDUA (kategori Affiliate Marketing Solution Management).

AMS API (/api/v2/ams/*) tidak bisa ditambahkan ke app "Seller In House System",
jadi toko diotorisasi ke app terpisah dengan partner_id/key sendiri
(SHOPEE_AMS_PARTNER_ID / SHOPEE_AMS_PARTNER_KEY). Tokennya disimpan di tabel
yang sama dengan penanda marketplace="shopee_ams" — tidak menyentuh token app
utama. Refresh berkala ikut `services/token_refresh.py`.

  GET /api/shopee-ams/oauth/auth      → redirect ke halaman otorisasi Shopee (publik)
  GET /api/shopee-ams/oauth/callback  → tukar code → token (publik)
  GET /api/shopee-ams/oauth/status    → status koneksi (login)
"""
from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken
from services.shopee_client import MARKETPLACE_AMS

logger = get_logger(__name__)
router = APIRouter(prefix="/api/shopee-ams", tags=["shopee-ams-oauth"])
router_public = APIRouter(prefix="/api/shopee-ams", tags=["shopee-ams-oauth"])

AUTH_PATH = "/api/v2/shop/auth_partner"
TOKEN_PATH = "/api/v2/auth/token/get"


def _dikonfigurasi() -> bool:
    return bool(settings.SHOPEE_AMS_PARTNER_ID and settings.SHOPEE_AMS_PARTNER_KEY)


def _redirect_uri() -> str:
    return (settings.SHOPEE_AMS_REDIRECT_URI
            or f"{settings.BACKEND_URL.rstrip('/')}/api/shopee-ams/oauth/callback")


def _sign(path: str, ts: int) -> str:
    base = f"{settings.SHOPEE_AMS_PARTNER_ID}{path}{ts}"
    return hmac.new(settings.SHOPEE_AMS_PARTNER_KEY.encode(), base.encode(), hashlib.sha256).hexdigest()


@router_public.get("/oauth/auth")
async def shopee_ams_auth():
    if not _dikonfigurasi():
        raise HTTPException(503, "SHOPEE_AMS_PARTNER_ID / SHOPEE_AMS_PARTNER_KEY belum dikonfigurasi.")
    ts = int(time.time())
    params = {"partner_id": settings.SHOPEE_AMS_PARTNER_ID, "timestamp": ts,
              "sign": _sign(AUTH_PATH, ts), "redirect": _redirect_uri()}
    return RedirectResponse(f"{settings.SHOPEE_API_BASE.rstrip('/')}{AUTH_PATH}?{urlencode(params)}")


async def toko_dikenal(db: AsyncSession, shop_id: int) -> bool:
    """Hanya toko yang SUDAH terhubung ke app utama (toko sendiri) yang boleh diikat.
    /oauth/auth publik (redirect Shopee tak membawa login), jadi tanpa daftar ini
    seller lain bisa mengotorisasi app kita untuk tokonya dan tokennya tersimpan di sini.
    Tabel token app utama bisa dipercaya karena callback-nya juga dijaga
    (`shopee_oauth.toko_boleh_terhubung`); env SHOPEE_SHOP_IDS_DIIZINKAN ikut berlaku."""
    sid = str(shop_id)
    if sid in {x.strip() for x in (settings.SHOPEE_SHOP_IDS_DIIZINKAN or "").split(",") if x.strip()}:
        return True
    ada = (await db.execute(select(OAuthToken.id).where(
        OAuthToken.marketplace == "shopee", OAuthToken.shop_id == sid,
        OAuthToken.is_active == True))).first()  # noqa: E712
    return ada is not None


def toko_dari_token(data: dict, shop_id: int | None) -> list[int]:
    """Otorisasi per toko membawa shop_id; otorisasi lewat AKUN UTAMA (main_account_id) tidak, dan token
    yang dikembalikan berlaku untuk semua toko di `shop_id_list`."""
    if shop_id:
        return [int(shop_id)]
    return [int(x) for x in (data.get("shop_id_list") or []) if str(x).isdigit()]


@router_public.get("/oauth/callback")
async def shopee_ams_callback(code: str = Query(...), shop_id: int | None = Query(None),
                              main_account_id: int | None = Query(None),
                              db: AsyncSession = Depends(get_db)):
    if not _dikonfigurasi():
        raise HTTPException(503, "Kredensial app Shopee Affiliate belum dikonfigurasi.")
    if not shop_id and not main_account_id:
        return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_ams_tanpa_toko")
    if shop_id and not await toko_dikenal(db, shop_id):
        logger.warning("Shopee AMS callback ditolak: shop_id=%s bukan toko yang terhubung", shop_id)
        return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_ams_toko_tidak_dikenal")
    ts = int(time.time())
    body = {"code": code, "partner_id": settings.SHOPEE_AMS_PARTNER_ID}
    body.update({"shop_id": shop_id} if shop_id else {"main_account_id": main_account_id})
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{settings.SHOPEE_API_BASE.rstrip('/')}{TOKEN_PATH}",
                params={"partner_id": settings.SHOPEE_AMS_PARTNER_ID, "timestamp": ts,
                        "sign": _sign(TOKEN_PATH, ts)},
                json=body)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:  # noqa: BLE001 — URL bisa memuat sign; hanya tipe galat yang dicatat
        logger.error("Shopee AMS token exchange gagal: %s", type(e).__name__)
        return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_ams_token_exchange_failed")

    err = data.get("error") or ""
    if err and err not in ("", "error_none", "success"):
        logger.error("Shopee AMS token error: %s", err)
        return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=error&msg={err}")

    # Akun utama bisa memegang toko lain; hanya toko yang sudah terhubung ke app utama yang disimpan.
    toko = [t for t in toko_dari_token(data, shop_id) if shop_id or await toko_dikenal(db, t)]
    if not toko:
        logger.warning("Shopee AMS: tidak ada toko dikenal di otorisasi akun utama %s", main_account_id)
        return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_ams_toko_tidak_dikenal")

    now = datetime.now(timezone.utc)
    for t in toko:
        sid = str(t)
        nilai = dict(
            access_token=data.get("access_token", ""),
            refresh_token=data.get("refresh_token", ""),
            expires_at=now + timedelta(seconds=int(data.get("expire_in", 14400))),
            refresh_expires_at=now + timedelta(seconds=int(data.get("refresh_token_expire_in", 86400 * 30))),
            raw_response={**data, "main_account_id": main_account_id}, is_active=True, updated_at=now,
        )
        row = (await db.execute(select(OAuthToken).where(
            OAuthToken.marketplace == MARKETPLACE_AMS, OAuthToken.shop_id == sid))).scalar_one_or_none()
        if row:
            for k, v in nilai.items():
                setattr(row, k, v)
        else:
            db.add(OAuthToken(marketplace=MARKETPLACE_AMS, shop_id=sid,
                              shop_name=data.get("shop_name") or sid, **nilai))
    await db.commit()
    logger.info("Shopee AMS token tersimpan: toko=%s (akun utama=%s)", toko, main_account_id)
    return RedirectResponse(f"{settings.FRONTEND_URL}/connections?status=success&marketplace=shopee_ams&shop={toko[0]}")


@router.get("/oauth/status")
async def shopee_ams_status(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(OAuthToken).where(
        OAuthToken.marketplace == MARKETPLACE_AMS, OAuthToken.is_active == True))).scalars().all()  # noqa: E712
    now = datetime.now(timezone.utc)
    return {
        "marketplace": MARKETPLACE_AMS,
        "configured": _dikonfigurasi(),
        "connected": bool(rows),
        "redirect_uri": _redirect_uri(),
        "auth_url": f"{settings.BACKEND_URL.rstrip('/')}/api/shopee-ams/oauth/auth" if _dikonfigurasi() else None,
        "connections": [{
            "shop_id": t.shop_id,
            "token_expired": bool(t.expires_at and t.expires_at < now),
            "refresh_expired": bool(t.refresh_expires_at and t.refresh_expires_at < now),
        } for t in rows],
    }
