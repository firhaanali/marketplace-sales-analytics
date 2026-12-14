from __future__ import annotations

import time
from datetime import datetime, timezone, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import OAuthToken

logger = get_logger(__name__)

TIKTOK_REFRESH_URL = "https://auth.tiktok-shops.com/api/v2/token/refresh"

# A full day of hourly retries before an access token lapses (was 6 h: six tries, then the shop is cut off).
REFRESH_THRESHOLD_HOURS = 24
# Refresh tokens cannot be renewed by the app; Lazada cut off ~30 days after each authorization
# (17 Aug -> 16 Sep, ~5 Nov -> 6 Dec 2026). Warn this many days before, while reconnecting is still painless.
SAMBUNG_ULANG_HARI = 5
# A failed refresh is retried hourly; tell the owner only once the access token is this close to lapsing.
GAGAL_DIKABARI_JAM = 12


def _parse_expire_at(val) -> datetime:
    """TikTok kadang return *_expire_in sebagai Unix timestamp ABSOLUT
    (mis. 1747929163), kadang sebagai detik relatif (3600). Threshold
    10^9 (~Sep 2001) cukup aman membedakan keduanya."""
    seconds = int(val or 0)
    if seconds > 1_000_000_000:
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


async def refresh_tiktok_token(
    db: AsyncSession, token_row: OAuthToken,
    app_key: str | None = None, app_secret: str | None = None,
) -> bool:
    if not token_row.refresh_token:
        logger.warning("TikTok shop=%s: tidak ada refresh_token", token_row.shop_id)
        return False

    now = datetime.now(timezone.utc)
    if token_row.refresh_expires_at and token_row.refresh_expires_at < now:
        logger.warning(
            "TikTok shop=%s: refresh_token sudah expired (%s) — perlu re-auth manual",
            token_row.shop_id, token_row.refresh_expires_at,
        )
        return False

    params = {
        "app_key":       app_key or settings.TIKTOK_APP_KEY,
        "app_secret":    app_secret or settings.TIKTOK_APP_SECRET,
        "refresh_token": token_row.refresh_token,
        "grant_type":    "refresh_token",
        "timestamp":     str(int(time.time())),
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(TIKTOK_REFRESH_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPStatusError as e:
        # Pesan bawaan memuat URL lengkap: app_secret & refresh_token ada di query.
        logger.error("TikTok refresh shop=%s gagal: HTTP %s", token_row.shop_id, e.response.status_code)
        return False
    except Exception as e:
        logger.error("TikTok refresh shop=%s gagal: %s", token_row.shop_id, type(e).__name__)
        return False

    if data.get("code") != 0:
        logger.error(
            "TikTok refresh shop=%s API error: %s",
            token_row.shop_id, data.get("message"),
        )
        return False

    token_data     = data.get("data", {})
    expires_in     = token_data.get("access_token_expire_in", 3600)
    refresh_exp_in = token_data.get("refresh_token_expire_in", 86400 * 30)

    token_row.access_token       = token_data.get("access_token", token_row.access_token)
    token_row.refresh_token      = token_data.get("refresh_token", token_row.refresh_token)
    token_row.expires_at         = _parse_expire_at(expires_in)
    token_row.refresh_expires_at = _parse_expire_at(refresh_exp_in)
    token_row.raw_response       = token_data
    token_row.updated_at         = now

    await db.commit()
    logger.info(
        "TikTok shop=%s token refreshed, new expires_at=%s",
        token_row.shop_id, token_row.expires_at,
    )
    return True


async def refresh_shopee_token(db: AsyncSession, token_row: OAuthToken) -> bool:
    if not token_row.refresh_token:
        logger.warning("Shopee shop=%s: tidak ada refresh_token", token_row.shop_id)
        return False

    now = datetime.now(timezone.utc)
    if token_row.refresh_expires_at and token_row.refresh_expires_at < now:
        logger.warning(
            "Shopee shop=%s: refresh_token sudah expired (%s) — perlu re-auth manual",
            token_row.shop_id, token_row.refresh_expires_at,
        )
        return False

    try:
        from services.shopee_client import _do_refresh
        await _do_refresh(db, token_row)
        logger.info(
            "Shopee shop=%s token refreshed, new expires_at=%s",
            token_row.shop_id, token_row.expires_at,
        )
        return True
    except Exception as e:
        logger.error("Shopee refresh shop=%s gagal: %s", token_row.shop_id, e)
        return False


async def refresh_lazada_token(db: AsyncSession, token_row: OAuthToken) -> bool:
    """Refresh token Lazada via LazadaClient.refresh. Token akses Lazada hanya
    berlaku 7 hari — WAJIB di-refresh atau koneksi putus."""
    from services.lazada_client import LazadaClient
    from sqlalchemy import update
    if not token_row.refresh_token:
        return False
    try:
        tok = await LazadaClient.refresh(token_row.refresh_token)
    except Exception as e:
        logger.warning("Refresh Lazada shop=%s gagal: %s", token_row.shop_id, e)
        return False
    now = datetime.now(timezone.utc)
    exp = int(tok.get("expires_in") or 0)
    rexp = int(tok.get("refresh_expires_in") or 0)
    await db.execute(
        update(OAuthToken).where(OAuthToken.id == token_row.id).values(
            access_token=tok.get("access_token") or token_row.access_token,
            refresh_token=tok.get("refresh_token") or token_row.refresh_token,
            expires_at=(now + timedelta(seconds=exp)) if exp else token_row.expires_at,
            refresh_expires_at=(now + timedelta(seconds=rexp)) if rexp else token_row.refresh_expires_at,
            updated_at=now,
        )
    )
    await db.commit()
    return True


async def refresh_expiring_tokens(db: AsyncSession) -> dict:
    now = datetime.now(timezone.utc)
    threshold = now + timedelta(hours=REFRESH_THRESHOLD_HOURS)

    rows = (await db.execute(
        select(OAuthToken).where(
            OAuthToken.marketplace.in_(["tiktok", "shopee", "shopee_ams", "lazada"]),
            OAuthToken.is_active == True,  # noqa: E712
            OAuthToken.expires_at < threshold,
            # Expired > 24h dilewati (perlu re-auth) kecuali refresh_token-nya masih berlaku.
            (OAuthToken.expires_at > now - timedelta(hours=24)) | (OAuthToken.refresh_expires_at > now),
        )
    )).scalars().all()

    refreshed = 0
    failed    = 0
    gagal: list[dict] = []
    for row in rows:
        if row.marketplace == "tiktok":
            ok = await refresh_tiktok_token(db, row)
        elif row.marketplace in ("shopee", "shopee_ams"):
            ok = await refresh_shopee_token(db, row)
        elif row.marketplace == "lazada":
            ok = await refresh_lazada_token(db, row)
        else:
            continue
        if ok:
            refreshed += 1
        else:
            failed += 1
            gagal.append({"marketplace": row.marketplace, "shop": row.shop_name or row.shop_id,
                          "expires_at": row.expires_at})

    return {"checked": len(rows), "refreshed": refreshed, "failed": failed, "gagal": gagal}


NAMA_MP = {"tiktok": "TikTok", "shopee": "Shopee", "shopee_ams": "Shopee AMS", "lazada": "Lazada"}
_WIB = timezone(timedelta(hours=7))


async def koneksi_putus(db: AsyncSession, now: datetime | None = None) -> list[OAuthToken]:
    """Active connections whose access token already expired (refresh failed or the refresh token ran out).

    Every sync drops such a shop in `get_connected_shop_ids`, so without this the shop just stops syncing:
    the Lazada token expired on 6 Dec 2026 and nothing said so for six days.
    """
    now = now or datetime.now(timezone.utc)
    return list((await db.execute(select(OAuthToken).where(
        OAuthToken.is_active == True,  # noqa: E712
        OAuthToken.expires_at < now,
    ).order_by(OAuthToken.marketplace, OAuthToken.shop_id))).scalars().all())


def teks_koneksi_putus(rows) -> str:
    from services.teks_id import mp, tanggal
    baris = [f"• {mp(r.marketplace)} {r.shop_name or r.shop_id}, terputus sejak {tanggal(r.expires_at, jam=True)}"
             for r in rows]
    return ("Koneksi ke toko berikut terputus, jadi sinkron pesanan, stok, dan promonya berhenti:\n"
            + "\n".join(baris)
            + "\n\nSambungkan ulang lewat menu Koneksi API.")


async def segera_putus(db: AsyncSession, now: datetime | None = None) -> list[OAuthToken]:
    """Active connections whose refresh token runs out within SAMBUNG_ULANG_HARI days: only a reconnect helps."""
    now = now or datetime.now(timezone.utc)
    return list((await db.execute(select(OAuthToken).where(
        OAuthToken.is_active == True,  # noqa: E712
        OAuthToken.refresh_expires_at > now,
        OAuthToken.refresh_expires_at < now + timedelta(days=SAMBUNG_ULANG_HARI),
    ).order_by(OAuthToken.marketplace, OAuthToken.shop_id))).scalars().all())


def teks_segera_putus(rows) -> str:
    from services.teks_id import mp, tanggal
    baris = [f"• {mp(r.marketplace)} {r.shop_name or r.shop_id}, izin habis {tanggal(r.refresh_expires_at, jam=True)}"
             for r in rows]
    return ("Izin aplikasi di toko berikut akan habis, dan aplikasi tidak bisa memperpanjangnya sendiri:\n"
            + "\n".join(baris)
            + "\n\nSambungkan ulang sebelum waktu itu lewat menu Koneksi API: login ke Seller Center, lalu setujui. "
            "Kalau terlewat, sinkron pesanan, stok, dan promo toko ini berhenti.")


def gagal_mepet(gagal: list[dict], now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    return [g for g in gagal if g["expires_at"] and g["expires_at"] - now < timedelta(hours=GAGAL_DIKABARI_JAM)]


def teks_refresh_gagal(gagal: list[dict]) -> str:
    from services.teks_id import mp, tanggal
    baris = [f"• {mp(g['marketplace'])} {g['shop']}, token habis {tanggal(g['expires_at'], jam=True, tahun=False)}"
             for g in gagal]
    return ("Aplikasi gagal memperpanjang token toko berikut dan akan terus mencoba tiap jam:\n" + "\n".join(baris)
            + "\n\nKalau sampai jam itu masih gagal, buka menu Koneksi API lalu tekan Perbarui Token atau Hubungkan Ulang.")
