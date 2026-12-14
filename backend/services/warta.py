"""Alerts that need the owner's action: email + push to superadmin devices, Telegram as well when configured.

The owner does not read Telegram (12 Dec 2026), which is how a Lazada connection stayed expired for six days.
Email goes through Resend's HTTPS API because Railway's Hobby plan blocks outbound SMTP. Without a verified
domain Resend only delivers to the address that owns the Resend account, which is exactly this use.
A link in an email opens Safari on iPhone, not the installed web app; tapping a push opens the app itself.
"""
from __future__ import annotations

import httpx

from config.logging_config import get_logger
from config.settings import settings
from config import profil

logger = get_logger(__name__)


def email_aktif() -> bool:
    return bool(settings.RESEND_API_KEY and settings.EMAIL_TUJUAN)


async def kirim_email(subjek: str, teks: str, url: str = "/") -> bool:
    if not email_aktif():
        return False
    tautan = settings.FRONTEND_URL.rstrip("/") + (url if url.startswith("/") else "/" + url)
    isi = f"{teks}\n\nBuka di aplikasi: {tautan}\n\nEmail ini dikirim otomatis oleh aplikasi {profil.NAMA_TOKO}."
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post("https://api.resend.com/emails",
                             headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
                             json={"from": settings.EMAIL_PENGIRIM, "to": [settings.EMAIL_TUJUAN],
                                   "subject": f"[{profil.NAMA_TOKO}] {subjek}", "text": isi})
    except httpx.HTTPError as e:
        logger.warning("Email peringatan gagal: %s", type(e).__name__)
        return False
    if r.status_code >= 300:
        # Only the error name: Resend's message can echo the recipient address.
        try:
            nama = r.json().get("name")
        except ValueError:
            nama = None
        logger.warning("Email peringatan ditolak: HTTP %s %s", r.status_code, nama or "")
        return False
    return True


def ringkas(teks: str, batas: int = 180) -> str:
    satu = " ".join(b.strip() for b in teks.splitlines() if b.strip())
    return satu if len(satu) <= batas else satu[: batas - 1].rstrip() + "…"


async def kirim_push(subjek: str, teks: str, url: str) -> int:
    """Superadmin devices only: these alerts carry money and business figures."""
    from config.database import AsyncSessionLocal
    from services import push_notif
    if not push_notif.aktif():
        return 0
    try:
        async with AsyncSessionLocal() as db:
            r = await push_notif.kirim(db, subjek, ringkas(teks), url=url, tag=f"warta:{subjek}", peran="superadmin")
        return int(r.get("terkirim") or 0)
    except Exception as e:  # noqa: BLE001 — a push failure must not stop the email
        logger.warning("Push peringatan gagal: %s", type(e).__name__)
        return 0


async def kirim_semua(subjek: str, teks: str, url: str = "/") -> dict:
    from services import push_notif
    from services.telegram_notify import send_telegram_message
    email = await kirim_email(subjek, teks, url)
    push = await kirim_push(subjek, teks, url)
    telegram = await send_telegram_message(teks, parse_mode="")
    # Telegram counts only while neither email nor push is set up: nobody reads it.
    sampai = (email or push > 0) if (email_aktif() or push_notif.aktif()) else telegram
    return {"email": email, "push": push, "telegram": telegram, "sampai": sampai}


async def peringatan(subjek: str, teks: str, url: str = "/") -> bool:
    """True = delivered to a channel the owner reads; callers mark an alert as sent only then."""
    return (await kirim_semua(subjek, teks, url))["sampai"]


async def kabar(subjek: str, teks: str, url: str = "/") -> bool:
    """Daily news (agenda): push + Telegram, no email; a daily email would bury the real alerts."""
    from services import push_notif
    from services.telegram_notify import send_telegram_message
    push = await kirim_push(subjek, teks, url)
    telegram = await send_telegram_message(teks, parse_mode="")
    return push > 0 if push_notif.aktif() else telegram
