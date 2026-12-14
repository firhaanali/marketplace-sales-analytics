from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timezone, timedelta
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
from services.galat import pesan_galat

logger = get_logger(__name__)
router        = APIRouter(prefix="/api/shopee", tags=["shopee-oauth"])
router_public = APIRouter(prefix="/api/shopee", tags=["shopee-oauth"])

SHOPEE_AUTH_PATH  = "/api/v2/shop/auth_partner"
SHOPEE_TOKEN_PATH = "/api/v2/auth/token/get"
SHOPEE_REFRESH_PATH = "/api/v2/auth/access_token/get"


def _sign(path: str, timestamp: int, access_token: str = "", shop_id: int = 0) -> str:
    key = settings.SHOPEE_PARTNER_KEY
    pid = settings.SHOPEE_PARTNER_ID
    base = f"{pid}{path}{timestamp}"
    if access_token:
        base += f"{access_token}{shop_id}"
    return hmac.new(key.encode(), base.encode(), hashlib.sha256).hexdigest()


def _base_url() -> str:
    return settings.SHOPEE_API_BASE.rstrip("/")


@router_public.get("/oauth/auth")
async def shopee_auth():
    if not settings.SHOPEE_PARTNER_ID or not settings.SHOPEE_PARTNER_KEY:
        raise HTTPException(503, "SHOPEE_PARTNER_ID / SHOPEE_PARTNER_KEY belum dikonfigurasi di .env")

    ts   = int(time.time())
    sign = _sign(SHOPEE_AUTH_PATH, ts)
    params = {
        "partner_id":   settings.SHOPEE_PARTNER_ID,
        "timestamp":    ts,
        "sign":         sign,
        "redirect":     settings.SHOPEE_REDIRECT_URI,
    }
    auth_url = f"{_base_url()}{SHOPEE_AUTH_PATH}?{urlencode(params)}"
    logger.info("Redirecting to Shopee OAuth: %s", auth_url)
    return RedirectResponse(auth_url)


async def toko_boleh_terhubung(db: AsyncSession, shop_id: int) -> bool:
    """Callback OAuth ini publik (redirect Shopee tak membawa login), jadi seller asing
    bisa mengotorisasi app kita untuk tokonya. Yang diterima: toko yang sudah punya baris
    token (sambung ulang), yang didaftarkan di SHOPEE_SHOP_IDS_DIIZINKAN, atau instalasi
    yang belum punya token Shopee sama sekali (penyambungan pertama)."""
    sid = str(shop_id)
    diizinkan = {x.strip() for x in (settings.SHOPEE_SHOP_IDS_DIIZINKAN or "").split(",") if x.strip()}
    if sid in diizinkan:
        return True
    baris = (await db.execute(select(OAuthToken.shop_id).where(
        OAuthToken.marketplace == "shopee"))).scalars().all()
    return not baris or sid in baris


@router_public.get("/oauth/callback")
async def shopee_callback(
    code:    str = Query(...),
    shop_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
):
    if not settings.SHOPEE_PARTNER_ID or not settings.SHOPEE_PARTNER_KEY:
        raise HTTPException(503, "Shopee credentials belum dikonfigurasi.")

    if not await toko_boleh_terhubung(db, shop_id):
        logger.warning("Shopee OAuth callback ditolak: shop_id=%s bukan toko yang dikenal", shop_id)
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_toko_tidak_dikenal")

    logger.info("Shopee OAuth callback: shop_id=%s", shop_id)

    ts   = int(time.time())
    sign = _sign(SHOPEE_TOKEN_PATH, ts)
    payload = {
        "code":       code,
        "shop_id":    shop_id,
        "partner_id": settings.SHOPEE_PARTNER_ID,
    }
    params = {
        "partner_id": settings.SHOPEE_PARTNER_ID,
        "timestamp":  ts,
        "sign":       sign,
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{_base_url()}{SHOPEE_TOKEN_PATH}",
                params=params,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        logger.error("Shopee token exchange failed: %s", e)
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=shopee_token_exchange_failed"
        )

    error = data.get("error") or data.get("message")
    if error and error not in ("", "success"):
        logger.error("Shopee token error: %s", data)
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg={error}"
        )

    access_token   = data.get("access_token", "")
    refresh_token  = data.get("refresh_token", "")
    expires_in     = int(data.get("expire_in", 14400))
    refresh_exp_in = int(data.get("refresh_token_expire_in", 86400 * 30))
    shop_name      = data.get("shop_name") or str(shop_id)

    now = datetime.now(timezone.utc)
    expires_at         = now + timedelta(seconds=expires_in)
    refresh_expires_at = now + timedelta(seconds=refresh_exp_in)
    shop_id_str        = str(shop_id)

    existing = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "shopee",
                OAuthToken.shop_id == shop_id_str,
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.access_token       = access_token
        existing.refresh_token      = refresh_token
        existing.expires_at         = expires_at
        existing.refresh_expires_at = refresh_expires_at
        existing.shop_name          = shop_name or existing.shop_name
        existing.raw_response       = data
        existing.is_active          = True
        existing.updated_at         = now
    else:
        db.add(OAuthToken(
            marketplace         = "shopee",
            shop_id             = shop_id_str,
            shop_name           = shop_name,
            access_token        = access_token,
            refresh_token       = refresh_token,
            expires_at          = expires_at,
            refresh_expires_at  = refresh_expires_at,
            raw_response        = data,
            is_active           = True,
        ))

    await db.commit()
    logger.info("Shopee token saved: shop_id=%s expires_at=%s", shop_id, expires_at)
    return RedirectResponse(
        f"{settings.FRONTEND_URL}/connections?status=success&marketplace=shopee&shop={shop_id}"
    )


@router.get("/oauth/status")
async def shopee_status(db: AsyncSession = Depends(get_db)):
    configured = bool(settings.SHOPEE_PARTNER_ID and settings.SHOPEE_PARTNER_KEY)

    tokens = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "shopee",
                OAuthToken.is_active == True,
            )
        )
    ).scalars().all()

    now = datetime.now(timezone.utc)
    connections = []
    for t in tokens:
        is_expired      = t.expires_at < now if t.expires_at else True
        refresh_expired = t.refresh_expires_at < now if t.refresh_expires_at else True
        connections.append({
            "shop_id":        t.shop_id,
            "shop_name":      t.shop_name,
            "connected_at":   t.created_at.isoformat() if t.created_at else None,
            "updated_at":     t.updated_at.isoformat() if t.updated_at else None,
            "token_expires":  t.expires_at.isoformat() if t.expires_at else None,
            "token_expired":  is_expired,
            "refresh_expires": t.refresh_expires_at.isoformat() if t.refresh_expires_at else None,
            "refresh_expired": refresh_expired,
            "can_refresh":    bool(t.refresh_token and not refresh_expired),
        })

    return {
        "marketplace": "shopee",
        "configured":  configured,
        "connected":   len(connections) > 0,
        "connections": connections,
        "auth_url":    f"{settings.BACKEND_URL}/api/shopee/oauth/auth" if configured else None,
    }


@router.post("/oauth/refresh")
async def shopee_refresh(
    shop_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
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
        raise HTTPException(404, f"Tidak ada token aktif untuk shop {shop_id}")
    if not token_row.refresh_token:
        raise HTTPException(400, "Tidak ada refresh_token tersimpan")

    ts   = int(time.time())
    sign = _sign(SHOPEE_REFRESH_PATH, ts)
    payload = {
        "refresh_token": token_row.refresh_token,
        "shop_id":       int(shop_id),
        "partner_id":    settings.SHOPEE_PARTNER_ID,
    }
    params = {
        "partner_id": settings.SHOPEE_PARTNER_ID,
        "timestamp":  ts,
        "sign":       sign,
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{_base_url()}{SHOPEE_REFRESH_PATH}",
                params=params,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        raise HTTPException(502, f"Refresh gagal: {pesan_galat(e)}")

    error = data.get("error") or data.get("message")
    if error and error not in ("", "success"):
        raise HTTPException(400, f"Shopee refresh error: {error}")

    now = datetime.now(timezone.utc)
    expires_in     = int(data.get("expire_in", 14400))
    refresh_exp_in = int(data.get("refresh_token_expire_in", 86400 * 30))

    token_row.access_token       = data.get("access_token", token_row.access_token)
    token_row.refresh_token      = data.get("refresh_token", token_row.refresh_token)
    token_row.expires_at         = now + timedelta(seconds=expires_in)
    token_row.refresh_expires_at = now + timedelta(seconds=refresh_exp_in)
    token_row.raw_response       = data
    token_row.updated_at         = now

    await db.commit()
    logger.info("Shopee token refreshed: shop_id=%s", shop_id)
    return {"success": True, "expires_at": token_row.expires_at.isoformat()}


@router.delete("/oauth/disconnect")
async def shopee_disconnect(
    shop_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    token_row = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "shopee",
                OAuthToken.shop_id == shop_id,
            )
        )
    ).scalar_one_or_none()

    if not token_row:
        raise HTTPException(404, "Token tidak ditemukan")

    token_row.is_active = False
    await db.commit()
    logger.info("Shopee token deactivated: shop_id=%s", shop_id)
    return {"success": True, "message": f"Koneksi Shopee shop {shop_id} dinonaktifkan"}
