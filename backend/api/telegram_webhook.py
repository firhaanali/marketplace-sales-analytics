"""
Webhook Telegram untuk persetujuan 1-tap (tombol Setujui/Tolak).

Publik (tanpa JWT) karena Telegram yang memanggil — dijaga tiga lapis:
secret header yang dibandingkan waktu-konstan, chat_id harus chat milik pemilik,
dan keputusan hanya mengeksekusi payload yang tersimpan di DB.
Mati (503) selama TELEGRAM_WEBHOOK_SECRET kosong atau TELEGRAM_APPROVAL_AKTIF=false.
"""
from __future__ import annotations

import re

import httpx
from pydantic import BaseModel
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from config.settings import settings
from deps.auth import require_role
from deps.staging import tolak_tulis_marketplace_di_staging
from services import aksi_harga_lazada, aksi_harga_shopee, aksi_harga_tiktok, aksi_iklan_shopee, aksi_komisi_kreator  # noqa: F401  (mendaftarkan eksekutor)
from services import aksi_usulan as au

logger = get_logger(__name__)

router_public = APIRouter(tags=["telegram-webhook"])
router_admin = APIRouter(tags=["telegram-webhook"])

_API = "https://api.telegram.org"


async def _telegram(metode: str, payload: dict) -> dict | None:
    url = f"{_API}/bot{settings.TELEGRAM_BOT_TOKEN}/{metode}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(url, json=payload)
        # Balasan galat Telegram (HTTP 400 dst.) tetap dikembalikan: isinya
        # {"ok": false, "description": ...} dan tidak memuat token.
        return resp.json()
    except Exception as e:
        # Jangan log pesan galat: URL-nya memuat token bot.
        logger.warning("Telegram %s gagal: %s", metode, type(e).__name__)
        return None


async def kirim_usulan(db: AsyncSession, usulan_id: int, usulan: dict) -> bool:
    # Buttons are useless while the webhook is off (it answers 503); the proposal still waits on the dashboard.
    if not settings.TELEGRAM_APPROVAL_AKTIF:
        return False
    hasil = await _telegram("sendMessage", {
        "chat_id": settings.TELEGRAM_CHAT_ID,
        "text": au.susun_pesan(usulan),
        "reply_markup": {"inline_keyboard": [[
            {"text": "Setujui", "callback_data": au.buat_callback(usulan_id, True)},
            {"text": "Tolak", "callback_data": au.buat_callback(usulan_id, False)},
        ]]},
    })
    mid = (((hasil or {}).get("result") or {}).get("message_id"))
    if mid:
        await au.catat_pesan_telegram(db, usulan_id, int(mid))
    return bool(mid)


@router_public.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(None),
    db: AsyncSession = Depends(get_db),
):
    if not settings.TELEGRAM_APPROVAL_AKTIF or not settings.TELEGRAM_WEBHOOK_SECRET:
        raise HTTPException(503, "Persetujuan Telegram belum diaktifkan.")
    if not au.secret_valid(x_telegram_bot_api_secret_token):
        raise HTTPException(403, "Secret tidak valid.")

    update = await request.json()
    cb = update.get("callback_query")
    if not cb:
        return {"ok": True}

    pesan = cb.get("message") or {}
    chat_id = (pesan.get("chat") or {}).get("id")
    if not au.chat_diizinkan(chat_id):
        logger.warning("Callback Telegram dari chat tak diizinkan diabaikan")
        return {"ok": True}

    parsed = au.baca_callback(cb.get("data"))
    if parsed is None:
        await _telegram("answerCallbackQuery", {"callback_query_id": cb.get("id"), "text": "Tombol tidak dikenali."})
        return {"ok": True}

    usulan_id, setuju = parsed
    oleh = f"telegram:{(cb.get('from') or {}).get('id')}"
    usulan = await au.putuskan(db, usulan_id, setuju, oleh)

    if usulan is None:
        teks = "Usulan ini sudah diputuskan atau sudah kedaluwarsa."
    elif not setuju:
        teks = f"Usulan #{usulan_id} ditolak."
    else:
        hasil = await au.jalankan(db, usulan)
        terverifikasi = (hasil.get("hasil") or {}).get("terverifikasi") if isinstance(hasil.get("hasil"), dict) else None
        if hasil["status"] != au.SELESAI:
            teks = f"Usulan #{usulan_id} GAGAL: {hasil['hasil'].get('galat', '')}"
        elif terverifikasi is False:
            # Ditulis, tetapi harga di marketplace tidak terbaca berubah (audit D3 R4).
            teks = (f"Usulan #{usulan_id} dikirim, TETAPI hasilnya belum terbaca di marketplace. "
                    f"Cek manual sebelum mengulang.")
        else:
            teks = f"Usulan #{usulan_id} dijalankan."

    await _telegram("answerCallbackQuery", {"callback_query_id": cb.get("id"), "text": teks[:190]})
    if pesan.get("message_id"):
        await _telegram("editMessageReplyMarkup", {
            "chat_id": chat_id, "message_id": pesan["message_id"], "reply_markup": {"inline_keyboard": []}})
        await _telegram("sendMessage", {"chat_id": chat_id, "text": teks,
                                        "reply_to_message_id": pesan["message_id"]})
    return {"ok": True}


@router_admin.post("/report/aksi-usulan/pasang-webhook")
async def pasang_webhook(request: Request, _user=Depends(require_role("superadmin"))):
    if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_WEBHOOK_SECRET:
        raise HTTPException(400, "TELEGRAM_BOT_TOKEN / TELEGRAM_WEBHOOK_SECRET belum diisi.")
    base = str(request.base_url).rstrip("/").replace("http://", "https://")
    hasil = await _telegram("setWebhook", {
        "url": f"{base}/telegram/webhook",
        "secret_token": settings.TELEGRAM_WEBHOOK_SECRET,
        "allowed_updates": ["callback_query"],
    })
    ok = bool(hasil and hasil.get("ok"))
    return {"url": f"{base}/telegram/webhook", "telegram_ok": ok,
            "alasan": None if ok else (hasil or {}).get("description", "tidak ada balasan"),
            "panjang_secret": len(settings.TELEGRAM_WEBHOOK_SECRET),
            "secret_karakter_valid": bool(re.fullmatch(r"[A-Za-z0-9_-]{1,256}", settings.TELEGRAM_WEBHOOK_SECRET))}


@router_admin.post("/report/aksi-usulan/uji")
async def usulan_uji(db: AsyncSession = Depends(get_db), _user=Depends(require_role("superadmin"))):
    if not settings.TELEGRAM_APPROVAL_AKTIF:
        raise HTTPException(503, "TELEGRAM_APPROVAL_AKTIF=false.")
    import time
    from datetime import datetime, timedelta, timezone
    payload = {"uji": int(time.time())}
    uid = await au.buat_usulan(db, jenis="uji", payload=payload, ttl_menit=30,
                               ringkasan="Usulan uji: ketuk Setujui atau Tolak. Tidak ada yang berubah di toko.")
    if uid is None:
        raise HTTPException(409, "Usulan uji identik masih menunggu.")
    usulan = {"id": uid, "jenis": "uji", "marketplace": None,
              "ringkasan": "Usulan uji: ketuk Setujui atau Tolak. Tidak ada yang berubah di toko.",
              "kedaluwarsa_at": datetime.now(timezone.utc) + timedelta(minutes=30)}
    return {"id": uid, "terkirim": await kirim_usulan(db, uid, usulan)}


@router_admin.post("/report/aksi-usulan/dari-peluang")
async def usulan_dari_peluang(
    maks: int = 3,
    pratinjau: bool = True,
    marketplace: str = "shopee",
    sku: str | None = None,
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_role("superadmin")),
):
    """Ubah peluang harga TikTok yang executable menjadi usulan Telegram (maks 3 per panggilan).

    Bawaan `pratinjau=true`: hanya menghitung kandidat + alasan penolakan, TIDAK membuat usulan
    dan TIDAK mengirim Telegram. Kirim sungguhan dengan `pratinjau=false`."""
    if not pratinjau and not settings.TELEGRAM_APPROVAL_AKTIF:
        raise HTTPException(503, "TELEGRAM_APPROVAL_AKTIF=false.")
    produsen = {"shopee": aksi_harga_shopee, "tiktok": aksi_harga_tiktok, "lazada": aksi_harga_lazada}.get(marketplace)
    if produsen is None:
        raise HTTPException(422, "marketplace harus shopee, tiktok, atau lazada")
    kwargs = {"hanya_sku": sku} if sku else {}
    hasil = await produsen.usulkan_dari_peluang(db, maks=max(1, min(maks, 5)), pratinjau=pratinjau, **kwargs)
    if pratinjau:
        return hasil
    for u in hasil["dibuat"]:
        u["terkirim"] = await kirim_usulan(db, u["id"], u)
        u.pop("kedaluwarsa_at", None)
    return hasil


@router_admin.get("/report/aksi-usulan")
async def daftar_usulan(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
    _user=Depends(require_role("superadmin")),
):
    from sqlalchemy import text
    rows = (await db.execute(text(
        "SELECT id, dibuat_at, kedaluwarsa_at, jenis, marketplace, ringkasan, "
        "CASE WHEN status = 'menunggu' AND kedaluwarsa_at <= now() THEN 'kedaluwarsa' ELSE status END AS status, "
        "diputuskan_at, diputuskan_oleh, hasil FROM aksi_usulan ORDER BY id DESC LIMIT :n"),
        {"n": max(1, min(limit, 200))})).all()

    def _iso(v):
        return v.isoformat() if v is not None else None

    return {"aktif": bool(settings.TELEGRAM_APPROVAL_AKTIF), "usulan": [{
        "id": r.id, "dibuat_at": _iso(r.dibuat_at), "kedaluwarsa_at": _iso(r.kedaluwarsa_at),
        "jenis": r.jenis, "marketplace": r.marketplace, "ringkasan": r.ringkasan,
        "status": r.status, "diputuskan_at": _iso(r.diputuskan_at), "diputuskan_oleh": r.diputuskan_oleh,
        "terverifikasi": (r.hasil or {}).get("terverifikasi") if isinstance(r.hasil, dict) else None,
        "galat": (r.hasil or {}).get("galat") if isinstance(r.hasil, dict) else None,
    } for r in rows]}


class Putusan(BaseModel):
    setuju: bool


_GALAT_AMAN = ("gerbang ditolak", "payload tanpa", "kontak penjual", "belum ada eksekutor", "rencana iklan")


@router_admin.post("/report/aksi-usulan/{usulan_id}/putuskan",
                   dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def putuskan_dari_dashboard(usulan_id: int, body: Putusan, db: AsyncSession = Depends(get_db),
                                  user=Depends(require_role("superadmin"))):
    """Approve/reject a pending proposal from the dashboard — same one-time decision and stored payload as the
    Telegram button. Approving MAY WRITE TO A STORE; the executor recomputes every gate first."""
    oleh = f"web:{getattr(user, 'username', None) or user.id}"
    usulan = await au.putuskan(db, usulan_id, body.setuju, oleh)
    if usulan is None:
        raise HTTPException(409, "Usulan ini sudah diputuskan atau sudah kedaluwarsa.")
    if not body.setuju:
        return {"status": au.DITOLAK}
    hasil = await au.jalankan(db, usulan)
    isi = hasil["hasil"] if isinstance(hasil.get("hasil"), dict) else {}
    galat = isi.get("galat")
    if galat and not str(galat).startswith(_GALAT_AMAN):
        # Marketplace error text is not returned to the browser; the full reason is in aksi_usulan/audit_logs.
        galat = "Marketplace menolak perubahan. Rincian tercatat di log audit."
    return {"status": hasil["status"], "terverifikasi": isi.get("terverifikasi"), "galat": galat}
