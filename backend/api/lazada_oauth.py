from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken
from services.lazada_client import LazadaClient
from services.galat import pesan_galat

logger = get_logger(__name__)

router        = APIRouter(prefix="/api/lazada", tags=["lazada-oauth"])
router_public = APIRouter(prefix="/api/lazada", tags=["lazada-oauth"])


@router_public.get("/oauth/auth")
async def lazada_auth():
    if not settings.LAZADA_APP_KEY:
        return {"error": "LAZADA_APP_KEY belum di-set di env"}
    auth_url = (
        f"{settings.LAZADA_AUTH_URL}?response_type=code&force_auth=true"
        f"&redirect_uri={settings.LAZADA_REDIRECT_URI}"
        f"&client_id={settings.LAZADA_APP_KEY}"
    )
    return RedirectResponse(auth_url)


@router_public.get("/oauth/callback")
async def lazada_callback(
    background_tasks: BackgroundTasks,
    code: str | None = Query(None),
    error: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if error or not code:
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg={error or 'no_code'}"
        )
    try:
        token = await LazadaClient.exchange_code(code)
    except Exception:
        logger.exception("Lazada token exchange gagal")
        return RedirectResponse(
            f"{settings.FRONTEND_URL}/connections?status=error&msg=lazada_token_exchange_failed"
        )

    access_token  = token.get("access_token")
    refresh_token = token.get("refresh_token")
    expires_in    = int(token.get("expires_in") or 0)
    refresh_exp   = int(token.get("refresh_expires_in") or 0)
    cui = (token.get("country_user_info") or [{}])
    info = cui[0] if isinstance(cui, list) and cui else {}
    shop_id = str(info.get("seller_id") or info.get("user_id") or "lazada_shop")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=expires_in) if expires_in else None
    refresh_expires_at = now + timedelta(seconds=refresh_exp) if refresh_exp else None

    existing = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.marketplace == "lazada",
            OAuthToken.shop_id == shop_id,
        )
    )).scalar_one_or_none()

    if existing:
        await db.execute(
            update(OAuthToken).where(OAuthToken.id == existing.id).values(
                access_token=access_token, refresh_token=refresh_token,
                expires_at=expires_at, refresh_expires_at=refresh_expires_at,
                is_active=True, raw_response=token, updated_at=now,
            )
        )
    else:
        db.add(OAuthToken(
            marketplace="lazada", shop_id=shop_id,
            shop_name=info.get("short_code"),
            access_token=access_token, refresh_token=refresh_token,
            expires_at=expires_at, refresh_expires_at=refresh_expires_at,
            is_active=True, raw_response=token,
        ))
    await db.commit()

    # A reconnect usually follows a gap (expired token): pull orders now instead of waiting for the
    # next scheduled sync, which left the shop looking "still not syncing" (12 Dec 2026).
    from api.lazada_sync import _run_bg
    from services.lazada_sync import periode_sinkron
    for periode in periode_sinkron(now):
        background_tasks.add_task(_run_bg, shop_id, periode)

    return RedirectResponse(
        f"{settings.FRONTEND_URL}/connections?status=success&marketplace=lazada&shop={shop_id}"
    )


@router.get("/oauth/status")
async def lazada_status(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.marketplace == "lazada",
            OAuthToken.is_active == True,  # noqa: E712
        )
    )).scalars().all()
    now = datetime.now(timezone.utc)
    auth_url = f"{settings.BACKEND_URL}/api/lazada/oauth/auth" if settings.LAZADA_APP_KEY else None
    return {
        "marketplace": "lazada",
        "configured":  bool(settings.LAZADA_APP_KEY),
        "connected":   len(rows) > 0,
        "auth_url":    auth_url,
        # Same shape as the TikTok/Shopee status: the Connections page reads token_expires/token_expired,
        # and under the old expires_at/expired names the 6 Dec expiry never showed there.
        "connections": [_status_koneksi(r, now) for r in rows],
    }


def _status_koneksi(r: OAuthToken, now: datetime) -> dict:
    refresh_expired = r.refresh_expires_at < now if r.refresh_expires_at else True
    return {
        "shop_id":         r.shop_id,
        "shop_name":       r.shop_name,
        "connected_at":    r.created_at.isoformat() if r.created_at else None,
        "updated_at":      r.updated_at.isoformat() if r.updated_at else None,
        "token_expires":   r.expires_at.isoformat() if r.expires_at else None,
        "token_expired":   r.expires_at < now if r.expires_at else True,
        "refresh_expires": r.refresh_expires_at.isoformat() if r.refresh_expires_at else None,
        "refresh_expired": refresh_expired,
        "can_refresh":     bool(r.refresh_token and not refresh_expired),
        "last_synced_at":  r.last_synced_at.isoformat() if r.last_synced_at else None,
    }


@router.post("/oauth/refresh")
async def lazada_refresh(shop_id: str, db: AsyncSession = Depends(get_db)):
    from fastapi import HTTPException
    row = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.marketplace == "lazada", OAuthToken.shop_id == shop_id,
            OAuthToken.is_active == True,  # noqa: E712
        )
    )).scalar_one_or_none()
    if not row or not row.refresh_token:
        raise HTTPException(404, "Token Lazada tidak ditemukan / tak ada refresh_token")
    try:
        tok = await LazadaClient.refresh(row.refresh_token)
    except Exception as e:
        raise HTTPException(500, f"Refresh Lazada gagal: {pesan_galat(e)[:200]}")
    now = datetime.now(timezone.utc)
    exp = int(tok.get("expires_in") or 0)
    rexp = int(tok.get("refresh_expires_in") or 0)
    await db.execute(
        update(OAuthToken).where(OAuthToken.id == row.id).values(
            access_token=tok.get("access_token") or row.access_token,
            refresh_token=tok.get("refresh_token") or row.refresh_token,
            expires_at=(now + timedelta(seconds=exp)) if exp else row.expires_at,
            refresh_expires_at=(now + timedelta(seconds=rexp)) if rexp else row.refresh_expires_at,
            updated_at=now,
        )
    )
    await db.commit()
    return {"ok": True, "shop_id": shop_id}


@router.delete("/oauth/disconnect")
async def lazada_disconnect(shop_id: str, db: AsyncSession = Depends(get_db)):
    await db.execute(
        update(OAuthToken).where(
            OAuthToken.marketplace == "lazada",
            OAuthToken.shop_id == shop_id,
        ).values(is_active=False)
    )
    await db.commit()
    return {"ok": True}
