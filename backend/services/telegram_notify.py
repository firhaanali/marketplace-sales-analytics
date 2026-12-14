from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx

# Zona waktu DITETAPKAN, bukan diambil dari server. `.astimezone()` tanpa
# argumen mengikuti zona waktu mesin — dan Railway berjalan di UTC, sehingga
# konversinya tidak melakukan apa pun sementara labelnya tetap ditulis "WIB".
# Akibatnya tiap peringatan tertulis 7 jam lebih awal dari kenyataan; pesan uji
# 14 Okt 2026 berbunyi "05:05 WIB" padahal terkirim 12:05.
WIB = timezone(timedelta(hours=7))

from config.settings import settings
from config import profil

logger = logging.getLogger(__name__)

_TELEGRAM_API = "https://api.telegram.org"

# State file untuk dedup notification — disimpan di tmp Railway
# (state hilang saat redeploy itu OK, paling kirim 1 noise message)
_STATE_FILE = Path("/tmp/telegram_last_sent.json")


def _is_enabled() -> bool:
    return bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_CHAT_ID)


async def send_telegram_message(text: str, parse_mode: str = "Markdown") -> bool:
    if not _is_enabled():
        return False

    url = f"{_TELEGRAM_API}/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id":    settings.TELEGRAM_CHAT_ID,
        "text":       text,
        "disable_web_page_preview": True,
    }
    # parse_mode kosong = teks polos. Perlu untuk teks bergaris bawah (nama
    # file, env var) yang di Markdown terbaca sebagai awal huruf miring dan
    # membuat Telegram menolak pesannya.
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                logger.warning("Telegram send failed: %s %s", resp.status_code, resp.text[:200])
                return False
            return True
    except Exception as e:
        logger.warning("Telegram send error: %s", e)
        return False


def _state_hash(items: list[dict]) -> str:
    sig = sorted(
        f"{it['id']}:{it['severity']}:{it['title']}"
        for it in items
        if it.get("severity") == "high"
    )
    return hashlib.sha256(json.dumps(sig).encode()).hexdigest()


def _load_state() -> dict:
    try:
        return json.loads(_STATE_FILE.read_text())
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    try:
        _STATE_FILE.write_text(json.dumps(state))
    except Exception as e:
        logger.warning("Telegram state save failed: %s", e)


async def notify_action_items_if_changed(items: list[dict]) -> bool:
    if not _is_enabled():
        return False

    high_items = [i for i in items if i.get("severity") == "high"]
    if not high_items:
        return False

    new_hash = _state_hash(items)
    state = _load_state()
    if state.get("last_hash") == new_hash:
        return False

    now = datetime.now(WIB)
    lines = [
        f"⚠️ *{profil.NAMA_TOKO}: {len(high_items)} Action Items Urgent*",
        f"_Dicek: {now.strftime('%d %b %Y %H:%M WIB')}_",
        "",
    ]
    for it in high_items[:10]:
        lines.append(f"• *{it['title']}*")
        if it.get("subtitle"):
            lines.append(f"  _{it['subtitle']}_")
    if len(high_items) > 10:
        lines.append(f"… dan {len(high_items) - 10} item lain")

    lines.append("")
    lines.append(f"👉 Buka {profil.URL_APLIKASI} untuk lihat detail")

    text = "\n".join(lines)
    ok = await send_telegram_message(text)
    if ok:
        state["last_hash"] = new_hash
        state["last_sent_at"] = now.isoformat()
        _save_state(state)
    return ok


async def notify_write_execute(
    *,
    action: str,
    user: str,
    summary: str,
    status: str,
    activity_id: str | None = None,
) -> bool:
    if not _is_enabled():
        return False

    icon = "✅" if status == "ok" else "❌"
    lines = [
        f"{icon} *Write Executed*, `{action}`",
        f"User: `{user}` · Status: *{status}*",
        "",
        summary,
    ]
    if activity_id:
        lines.append(f"\nActivity ID: `{activity_id}`")
    now = datetime.now(WIB)
    lines.append(f"\n_{now.strftime('%d %b %Y %H:%M WIB')}_")

    return await send_telegram_message("\n".join(lines))


async def send_test_message() -> dict:
    if not _is_enabled():
        return {"sent": False, "reason": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID belum di-set di env"}

    text = (
        f"✅ *{profil.NAMA_TOKO} Test Message*\n\n"
        f"Telegram notification aktif!\n"
        f"_{datetime.now(WIB).strftime('%d %b %Y %H:%M WIB')}_"
    )
    ok = await send_telegram_message(text)
    return {"sent": ok, "reason": None if ok else "Gagal kirim (cek bot token + chat_id)"}
