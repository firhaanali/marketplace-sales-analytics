"""Webhook pesanan TikTok & Shopee → notifikasi dalam hitungan detik.

Publik (marketplace yang memanggil), dijaga tanda tangan HMAC per marketplace:
- TikTok: header Authorization = hex HMAC-SHA256(app_secret, app_key + body mentah)
- Shopee: header Authorization = hex HMAC-SHA256(Live Push Partner Key, URL callback + "|" + body mentah)
- Lazada: header Authorization = hex HMAC-SHA256(app_secret, app_key + body mentah) — terbukti 24 Nov 2026
  (pesan uji Push Mechanism diterima)
  (kunci push dibuat terpisah di konsol Push Mechanism → env SHOPEE_PUSH_PARTNER_KEY)
Balas 200 kosong secepatnya; detail pesanan dibaca di latar. Pemeriksa tiap menit
(services/pesanan_masuk) tetap berjalan sebagai cadangan bila webhook terlambat/putus.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response

from config.logging_config import get_logger
from config.settings import settings
from services import pesanan_masuk, siklus_stok

logger = get_logger(__name__)

router_public = APIRouter(prefix="/webhook", tags=["webhook-marketplace"])

TIKTOK_ORDER_STATUS = 1
LAZADA_PESANAN = 0      # message_type 0 = perubahan status pesanan (Lazada Push Mechanism)
LAZADA_BARU = {"UNPAID", "PENDING"}   # a newly placed order; later statuses ride the scheduled sync
SHOPEE_ORDER_STATUS = 3
SHOPEE_RESERVED_STOCK = 8   # reserved_stock_change_push: stok tertahan berubah (pesanan dibuat/dibatalkan)


def _cocok(kunci: str, pesan: bytes, tanda: str) -> bool:
    if not kunci or not tanda:
        return False
    hitung = hmac.new(kunci.encode(), pesan, hashlib.sha256).hexdigest()
    return hmac.compare_digest(hitung, tanda.strip().lower())


def tanda_tiktok_sah(body: bytes, tanda: str) -> bool:
    return _cocok(settings.TIKTOK_APP_SECRET, settings.TIKTOK_APP_KEY.encode() + body, tanda)


def diagnosa_tiktok(body: bytes, tanda: str) -> dict:
    """Petunjuk MENGAPA tanda tangan ditolak, tanpa membocorkan kunci: hanya boolean dan panjang.
    Dipakai untuk membedakan 'app yang mendaftarkan webhook beda dari app di env' (tidak ada yang cocok)
    dari 'rumus tanda tangan berbeda' (varian lain cocok)."""
    kunci = settings.TIKTOK_APP_SECRET
    try:
        isi = json.loads(body or b"{}")
        isi = isi if isinstance(isi, dict) else {}
    except ValueError:
        isi = {}
    return {
        "tipe_event": isi.get("type"), "kunci_body": sorted(isi.keys())[:10], "ada_shop_id": bool(isi.get("shop_id")),
        "app_key_awal": settings.TIKTOK_APP_KEY[:4],
        "ada_header": bool(tanda), "panjang_tanda": len(tanda.strip()), "panjang_body": len(body),
        "secret_terisi": bool(kunci), "app_key_terisi": bool(settings.TIKTOK_APP_KEY),
        "cocok_body_saja": _cocok(kunci, body, tanda),
        "cocok_key_plus_body": _cocok(kunci, settings.TIKTOK_APP_KEY.encode() + body, tanda),
    }


def tanda_lazada_sah(body: bytes, tanda: str) -> bool:
    return _cocok(settings.LAZADA_APP_SECRET, settings.LAZADA_APP_KEY.encode() + body, tanda)


def diagnosa_lazada(body: bytes, tanda: str) -> dict:
    kunci = settings.LAZADA_APP_SECRET
    try:
        isi = json.loads(body or b"{}")
        isi = isi if isinstance(isi, dict) else {}
    except ValueError:
        isi = {}
    return {
        "tipe_pesan": isi.get("message_type"), "kunci_body": sorted(isi.keys())[:10],
        "ada_header": bool(tanda), "panjang_tanda": len(tanda.strip()), "panjang_body": len(body),
        "secret_terisi": bool(kunci), "cocok_body_saja": _cocok(kunci, body, tanda),
        "cocok_key_plus_body": _cocok(kunci, settings.LAZADA_APP_KEY.encode() + body, tanda),
    }


def tanda_shopee_sah(url: str, body: bytes, tanda: str) -> bool:
    pesan = url.encode() + b"|" + body
    return any(_cocok(k, pesan, tanda) for k in (settings.SHOPEE_PUSH_PARTNER_KEY, settings.SHOPEE_PARTNER_KEY) if k)


def _url_shopee(request: Request) -> list[str]:
    """Shopee menandatangani URL persis yang didaftarkan. Di balik proxy Railway skema terbaca
    http, jadi coba alamat publik resmi dulu lalu alamat dari header Host."""
    path = request.url.path
    kandidat = [settings.PUBLIC_BASE_URL.rstrip("/") + path]
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    if host:
        kandidat.append(f"https://{host}{path}")
    return list(dict.fromkeys(kandidat))


def _catat(marketplace: str, **isi) -> None:
    # Counters persist across events so a mix of accepted/rejected pushes (e.g. a second app still
    # subscribed with another secret) is visible instead of hidden behind the last event.
    lama = pesanan_masuk.STATUS.setdefault("webhook", {}).get(marketplace) or {}
    sekarang = datetime.now(timezone.utc).isoformat()
    ditolak = bool(isi.get("ditolak"))
    pesanan_masuk.STATUS["webhook"][marketplace] = {
        "terakhir": sekarang, **isi,
        "jumlah_diterima": lama.get("jumlah_diterima", 0) + (0 if ditolak else 1),
        "jumlah_ditolak": lama.get("jumlah_ditolak", 0) + (1 if ditolak else 0),
        "terakhir_diterima": lama.get("terakhir_diterima") if ditolak else sekarang,
        "terakhir_ditolak": sekarang if ditolak else lama.get("terakhir_ditolak"),
    }


async def _proses(marketplace: str, shop_id: str, order_id: str) -> None:
    from config.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            hasil = await pesanan_masuk.dari_webhook(db, marketplace, shop_id, order_id)
        if hasil.get("baru"):
            logger.info("Webhook %s %s dikabari", marketplace, order_id)
    except Exception as e:  # noqa: BLE001 — pemeriksa tiap menit akan menangkapnya
        logger.warning("Webhook %s %s gagal diproses: %s", marketplace, order_id, type(e).__name__)


def _json(body: bytes) -> dict:
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Body bukan JSON")
    return data if isinstance(data, dict) else {}


@router_public.post("/tiktok", status_code=200)
async def tiktok(request: Request, latar: BackgroundTasks):
    body = await request.body()
    if not tanda_tiktok_sah(body, request.headers.get("authorization", "")):
        _catat("tiktok", ditolak=True, **diagnosa_tiktok(body, request.headers.get("authorization", "")))
        raise HTTPException(status_code=401, detail="Tanda tangan tidak sah")
    data = _json(body)
    isi = data.get("data") or {}
    status = str(isi.get("order_status") or "").upper()
    _catat("tiktok", tipe=data.get("type"), status=status)
    if data.get("type") == TIKTOK_ORDER_STATUS and isi.get("order_id"):
        siklus_stok.minta(pesanan_baru=status in pesanan_masuk.WEBHOOK_STATUS["tiktok"])
    if (data.get("type") == TIKTOK_ORDER_STATUS and isi.get("order_id")
            and status in pesanan_masuk.WEBHOOK_STATUS["tiktok"]):
        latar.add_task(_proses, "tiktok", str(data.get("shop_id") or ""), str(isi["order_id"]))
    return Response(status_code=200)


@router_public.post("/shopee", status_code=200)
async def shopee(request: Request, latar: BackgroundTasks):
    body = await request.body()
    tanda = request.headers.get("authorization", "")
    if not any(tanda_shopee_sah(u, body, tanda) for u in _url_shopee(request)):
        _catat("shopee", ditolak=True)
        raise HTTPException(status_code=401, detail="Tanda tangan tidak sah")
    data = _json(body)
    isi = data.get("data") or {}
    status = str(isi.get("status") or "").upper()
    _catat("shopee", kode=data.get("code"), status=status)
    if data.get("code") == SHOPEE_ORDER_STATUS and isi.get("ordersn"):
        siklus_stok.minta(pesanan_baru=status in pesanan_masuk.WEBHOOK_STATUS["shopee"])
    elif data.get("code") == SHOPEE_RESERVED_STOCK:
        siklus_stok.minta(pesanan_baru=False)       # stock-only event: matters only when mirroring stock
    if (data.get("code") == SHOPEE_ORDER_STATUS and isi.get("ordersn")
            and status in pesanan_masuk.WEBHOOK_STATUS["shopee"]):
        latar.add_task(_proses, "shopee", str(data.get("shop_id") or ""), str(isi["ordersn"]))
    return Response(status_code=200)


@router_public.post("/lazada", status_code=200)
async def lazada(request: Request):
    """Push pesanan Lazada -> satu putaran sinkron (jeda sama dengan TikTok/Shopee). Notifikasi pesanan
    baru tetap dari pemeriksa tiap menit; push ini hanya mempercepat data di dashboard."""
    body = await request.body()
    tanda = request.headers.get("authorization", "")
    if not tanda_lazada_sah(body, tanda):
        _catat("lazada", ditolak=True, **diagnosa_lazada(body, tanda))
        raise HTTPException(status_code=401, detail="Tanda tangan tidak sah")
    data = _json(body)
    status = str((data.get("data") or {}).get("order_status") or "").upper()
    _catat("lazada", tipe_pesan=data.get("message_type"), status=status)
    if data.get("message_type") == LAZADA_PESANAN:
        siklus_stok.minta(pesanan_baru=status in LAZADA_BARU)
    return Response(status_code=200)
