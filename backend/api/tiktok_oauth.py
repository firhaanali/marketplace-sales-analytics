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
from services.tiktok_client import fetch_shop_info as _fetch_shop_info
from services.galat import pesan_galat

logger = get_logger(__name__)


def _parse_expire_at(val) -> datetime:
    """TikTok kadang return *_expire_in sebagai Unix timestamp ABSOLUT
    (mis. 1747929163 = Mei 2025), kadang sebagai detik relatif (3600).
    Threshold 10^9 (~Sep 2001) cukup aman membedakan keduanya."""
    seconds = int(val or 0)
    if seconds > 1_000_000_000:
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)
router        = APIRouter(prefix="/api/tiktok", tags=["tiktok-oauth"])
router_public = APIRouter(prefix="/api/tiktok", tags=["tiktok-oauth"])

TIKTOK_AUTH_URL = "https://services.tiktokshop.com/open/authorize"
TIKTOK_TOKEN_URL = "https://auth.tiktok-shops.com/api/v2/token/get"
TIKTOK_REFRESH_URL = "https://auth.tiktok-shops.com/api/v2/token/refresh"


def _sign_tiktok(params: dict, app_secret: str) -> str:
    """
    TikTok Shop API request signing.
    Semua param (kecuali sign dan access_token) diurutkan alfabet lalu di-hash.
    """
    exclude = {"sign", "access_token"}
    sorted_keys = sorted(k for k in params if k not in exclude)
    base = app_secret + "".join(f"{k}{params[k]}" for k in sorted_keys) + app_secret
    return hmac.new(
        app_secret.encode(),
        base.encode(),
        hashlib.sha256,
    ).hexdigest()


def _app_conf(app: str) -> tuple[str, str, str, str]:
    return (settings.TIKTOK_APP_KEY, settings.TIKTOK_APP_SECRET,
            settings.TIKTOK_REDIRECT_URI, "tiktok")


def _mulai_auth(app: str) -> RedirectResponse:
    app_key, _, redirect_uri, _ = _app_conf(app)
    if not app_key:
        raise HTTPException(
            status_code=503,
            detail=f"App key TikTok ({app}) belum dikonfigurasi. Isi di .env backend.",
        )
    auth_url = f"{TIKTOK_AUTH_URL}?{urlencode({'app_key': app_key, 'redirect_uri': redirect_uri})}"
    logger.info("Redirecting to TikTok OAuth (%s): %s", app, auth_url)
    return RedirectResponse(auth_url)


@router_public.get("/oauth/auth")
async def tiktok_auth():
    return _mulai_auth("main")


@router_public.get("/oauth/callback")
@router_public.get("/oauth/callback-affiliate")
async def tiktok_callback(
    code: str | None = Query(None),
    auth_code: str | None = Query(None),
    shop_id: str | None = Query(None),
    shop_cipher: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Callback app utama. `callback-affiliate` = redirect URI yang terdaftar di Partner Center."""
    return await _tukar_dan_simpan("main", code, auth_code, shop_id, shop_cipher, db)


async def _tukar_dan_simpan(
    app: str,
    code: str | None,
    auth_code: str | None,
    shop_id: str | None,
    shop_cipher: str | None,
    db: AsyncSession,
):
    app_key, app_secret, _, marketplace = _app_conf(app)
    if not app_key or not app_secret:
        raise HTTPException(status_code=503,
                            detail=f"Kredensial TikTok ({app}) belum dikonfigurasi.")

    actual_code = code or auth_code
    if not actual_code:
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=missing_code"
        )

    logger.info("TikTok OAuth callback: shop_id=%s", shop_id)

    ts = int(time.time())
    params = {
        "app_key":      app_key,
        "app_secret":   app_secret,
        "auth_code":    actual_code,
        "grant_type":   "authorized_code",
        "timestamp":    str(ts),
    }
    params["sign"] = _sign_tiktok(params, app_secret)

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(TIKTOK_TOKEN_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        logger.error("Token exchange failed: %s", e)
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=token_exchange_failed"
        )

    if data.get("code") != 0:
        msg = data.get("message", "unknown")
        logger.error("TikTok token error: %s", data)
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg={msg}"
        )

    token_data = data.get("data", {})
    access_token   = token_data.get("access_token", "")
    refresh_token  = token_data.get("refresh_token", "")
    expires_in     = token_data.get("access_token_expire_in", 3600)
    refresh_exp_in = token_data.get("refresh_token_expire_in", 86400 * 30)

    now = datetime.now(timezone.utc)
    expires_at         = _parse_expire_at(expires_in)
    refresh_expires_at = _parse_expire_at(refresh_exp_in)

    # Custom app: open_id = identitas toko; Public app: shop_id di callback URL
    shop_id = (
        shop_id
        or str(token_data.get("open_id", ""))
        or str(token_data.get("shop_id", ""))
        or str(token_data.get("seller_id", ""))
    )
    shop_id = shop_id.strip() or None
    if not shop_id:
        logger.error("TikTok callback: tidak ada shop_id/open_id. token_data keys=%s", list(token_data.keys()))
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=missing_shop_id"
        )

    shop_name = token_data.get("seller_name") or token_data.get("shop_name") or ""

    shop_code: str | None = None
    if not shop_cipher:
        shop_cipher, shop_code = await _fetch_shop_info(access_token, app_key, app_secret)
        logger.info("TikTok shop info fetched: cipher=%s code=%s", shop_cipher, shop_code)
    else:
        _, shop_code = await _fetch_shop_info(access_token, app_key, app_secret)
        logger.info("TikTok shop_code fetched: %s", shop_code)

    if not shop_code and settings.TIKTOK_SHOP_CODE:
        shop_code = settings.TIKTOK_SHOP_CODE

    existing = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == marketplace,
                OAuthToken.shop_id == shop_id,
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.access_token       = access_token
        existing.refresh_token      = refresh_token
        existing.expires_at         = expires_at
        existing.refresh_expires_at = refresh_expires_at
        existing.shop_name          = shop_name or existing.shop_name
        existing.shop_cipher        = shop_cipher or existing.shop_cipher
        existing.shop_code          = shop_code or existing.shop_code
        existing.raw_response       = token_data
        existing.is_active          = True
        existing.updated_at         = now
    else:
        db.add(OAuthToken(
            marketplace         = marketplace,
            shop_id             = shop_id,
            shop_name           = shop_name,
            shop_cipher         = shop_cipher,
            shop_code           = shop_code,
            access_token        = access_token,
            refresh_token       = refresh_token,
            expires_at          = expires_at,
            refresh_expires_at  = refresh_expires_at,
            raw_response        = token_data,
            is_active           = True,
        ))

    await db.commit()
    logger.info("TikTok token saved: app=%s marketplace=%s shop_id=%s expires_at=%s",
                app, marketplace, shop_id, expires_at)

    return RedirectResponse(
        f"{settings.FRONTEND_URL}/connections?status=success&shop={shop_id}"
    )


@router.get("/oauth/status")
async def tiktok_status(db: AsyncSession = Depends(get_db)):
    configured = bool(settings.TIKTOK_APP_KEY and settings.TIKTOK_APP_SECRET)

    tokens = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.is_active == True,
            )
        )
    ).scalars().all()

    now = datetime.now(timezone.utc)

    connections = []
    for t in tokens:
        is_expired = t.expires_at < now if t.expires_at else True
        refresh_expired = t.refresh_expires_at < now if t.refresh_expires_at else True
        connections.append({
            "shop_id":       t.shop_id,
            "shop_name":     t.shop_name,
            "connected_at":  t.created_at.isoformat() if t.created_at else None,
            "updated_at":    t.updated_at.isoformat() if t.updated_at else None,
            "token_expires": t.expires_at.isoformat() if t.expires_at else None,
            "token_expired": is_expired,
            "refresh_expires": t.refresh_expires_at.isoformat() if t.refresh_expires_at else None,
            "refresh_expired": refresh_expired,
            "can_refresh":   bool(t.refresh_token and not refresh_expired),
        })

    return {
        "marketplace":  "tiktok",
        "configured":   configured,
        "connected":    len(connections) > 0,
        "connections":  connections,
        "auth_url":     f"{settings.BACKEND_URL}/api/tiktok/oauth/auth" if configured else None,
    }


@router.post("/oauth/refresh")
async def tiktok_refresh(
    shop_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    token_row = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.shop_id == shop_id,
                OAuthToken.is_active == True,
            )
        )
    ).scalar_one_or_none()

    if not token_row:
        raise HTTPException(status_code=404, detail=f"Tidak ada token aktif untuk shop {shop_id}")

    if not token_row.refresh_token:
        raise HTTPException(status_code=400, detail="Tidak ada refresh_token tersimpan")

    ts = int(time.time())
    params = {
        "app_key":       settings.TIKTOK_APP_KEY,
        "app_secret":    settings.TIKTOK_APP_SECRET,
        "refresh_token": token_row.refresh_token,
        "grant_type":    "refresh_token",
        "timestamp":     str(ts),
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(TIKTOK_REFRESH_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Refresh gagal: {pesan_galat(e)}")

    if data.get("code") != 0:
        raise HTTPException(status_code=400, detail=data.get("message", "Refresh error"))

    token_data     = data.get("data", {})
    now            = datetime.now(timezone.utc)
    expires_in     = token_data.get("access_token_expire_in", 3600)
    refresh_exp_in = token_data.get("refresh_token_expire_in", 86400 * 30)

    token_row.access_token       = token_data.get("access_token", token_row.access_token)
    token_row.refresh_token      = token_data.get("refresh_token", token_row.refresh_token)
    token_row.expires_at         = _parse_expire_at(expires_in)
    token_row.refresh_expires_at = _parse_expire_at(refresh_exp_in)
    token_row.raw_response       = token_data
    token_row.updated_at         = now

    await db.commit()
    logger.info("TikTok token refreshed: shop_id=%s", shop_id)

    return {"success": True, "expires_at": token_row.expires_at.isoformat()}


@router.post("/oauth/reset-cipher")
async def tiktok_reset_cipher(
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import update
    result = await db.execute(
        update(OAuthToken)
        .where(OAuthToken.marketplace == "tiktok")
        .values(shop_cipher=None)
    )
    await db.commit()
    return {"ok": True, "rows_updated": result.rowcount}


@router.delete("/oauth/disconnect")
async def tiktok_disconnect(
    shop_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    token_row = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.shop_id == shop_id,
            )
        )
    ).scalar_one_or_none()

    if not token_row:
        raise HTTPException(status_code=404, detail="Token tidak ditemukan")

    token_row.is_active = False
    await db.commit()
    logger.info("TikTok token deactivated: shop_id=%s", shop_id)

    return {"success": True, "message": f"Koneksi TikTok shop {shop_id} dinonaktifkan"}
