"""Pemeriksa pesanan baru tiap menit → Web Push segera, tanpa menunggu sinkron pesanan penuh.

Sinkron pesanan (tiap SYNC_PESANAN_MENIT) menulis ke clean_sales lalu baru memberi tahu, jadi
notifikasi bisa terlambat 20 menit lebih. Di sini tiap marketplace cukup ditanya "pesanan yang
dibuat 60 menit terakhir" (1 panggilan bila tidak ada yang baru); yang belum pernah dikabari
langsung dikirim. Tidak menulis clean_sales — itu tetap tugas sinkron.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services import push_notif

logger = get_logger(__name__)

JENDELA_DETIK = 3600
STATUS: dict = {}
# Belum dibayar / batal tidak dikabari; COD langsung berstatus menunggu kirim.
_TIKTOK_LEWATI = {"UNPAID", "CANCELLED"}
_SHOPEE_LEWATI = {"UNPAID", "CANCELLED", "IN_CANCEL"}
_LAZADA_LEWATI = {"unpaid", "canceled", "cancelled"}
# Pemeriksa & webhook berbagi daftar "sudah dikabari" — kunci mencegah keduanya mengirim pesanan yang sama.
_KUNCI = asyncio.Lock()
# Client per toko disimpan di memori: tiap putaran membaca token dari DB membuat Neon tidak
# pernah tidur (tidur setelah 5 menit tanpa query) — compute menyala 24 jam. Token yang
# diganti sebelum waktunya ditangani periksa(): marketplace yang gagal dimuat ulang.
_KLIEN_TTL_DETIK = 3600
_klien: dict[str, tuple[float, list]] = {}


async def _klien_toko(marketplace: str, buat) -> list:
    t, isi = _klien.get(marketplace, (0.0, []))
    if time.monotonic() - t >= _KLIEN_TTL_DETIK:
        isi = await buat()
        _klien[marketplace] = (time.monotonic(), isi)
    return isi


def _detik(v) -> int | None:
    try:
        return int(v) or None
    except (TypeError, ValueError):
        return None


def _dari_tiktok(o) -> dict:
    items = o.sku_list or []
    return {
        "marketplace": "tiktok", "order_id": o.order_id,
        "produk": items[0].get("product_name") if items else None,
        "qty": sum(int(i.get("quantity", 1) or 1) for i in items),
        "nilai": sum(float(i.get("sale_price", 0) or 0) * int(i.get("quantity", 1) or 1) for i in items),
        "batas_kirim": _detik((o.raw or {}).get("shipping_due_time") or (o.raw or {}).get("rts_sla_time")),
    }


def _dari_shopee(o) -> dict:
    return {
        "marketplace": "shopee", "order_id": o.order_sn,
        "produk": o.items[0].item_name if o.items else None,
        "qty": sum(int(it.quantity) for it in o.items),
        "nilai": sum(float(it.deal_price) * int(it.quantity) for it in o.items),
        "batas_kirim": _detik((o.raw or {}).get("ship_by_date")),
    }


async def _tiktok(db: AsyncSession, sejak: int, sampai: int) -> list[dict]:
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    async def buat():
        return [await TikTokClient.from_db(db, s) for s in await get_connected_shop_ids(db)]
    hasil = []
    for client in await _klien_toko("tiktok", buat):
        async with client:
            async for o in client.iter_orders(sejak, sampai):
                if str(o.order_status).upper() not in _TIKTOK_LEWATI:
                    hasil.append(_dari_tiktok(o))
    return hasil


async def _shopee(db: AsyncSession, sejak: int, sampai: int) -> list[dict]:
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    async def buat():
        return [await ShopeeClient.from_db(db, s) for s in await get_connected_shop_ids(db)]
    hasil = []
    for client in await _klien_toko("shopee", buat):
        async with client:
            sn: list[str] = []
            async for batch in client.iter_orders(sejak, sampai):
                sn.extend(batch)
            for i in range(0, len(sn), 50):
                for o in await client.get_order_details(sn[i:i + 50]):
                    if str(o.order_status).upper() not in _SHOPEE_LEWATI:
                        hasil.append(_dari_shopee(o))
    return hasil


async def _lazada(db: AsyncSession, sejak: int, _sampai: int, dikabari: set[str]) -> list[dict]:
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids
    async def buat():
        # LazadaClient tidak bisa dipakai lagi setelah ditutup — simpan tokennya saja.
        pasangan = []
        for s in await get_connected_shop_ids(db):
            async with await LazadaClient.from_db(db, s) as c:
                pasangan.append((s, c.access_token))
        return pasangan
    hasil = []
    for shop, token in await _klien_toko("lazada", buat):
        async with LazadaClient(access_token=token, shop_id=shop) as client:
            async for o in client.iter_orders(created_after=datetime.fromtimestamp(sejak, tz=timezone.utc)):
                oid = str(o.get("order_id") or o.get("order_number") or "")
                st = str((o.get("statuses") or [""])[0]).strip().lower()
                if not oid or st in _LAZADA_LEWATI:
                    continue
                if f"lazada:{oid}" in dikabari:
                    hasil.append({"marketplace": "lazada", "order_id": oid})
                    continue
                items = await client.get_order_items(oid)
                hasil.append({
                    "marketplace": "lazada", "order_id": oid,
                    "produk": items[0].get("name") if items else None,
                    "qty": len(items),
                    "nilai": sum(float(it.get("paid_price") or 0) for it in items),
                })
    return hasil


async def periksa(db: AsyncSession) -> dict:
    """Satu putaran. Putaran pertama (penanda belum ada) hanya menanam daftar tanpa mengirim."""
    if not push_notif.aktif():
        return {"aktif": False}
    sampai = int(time.time())
    sejak = sampai - JENDELA_DETIK
    dikabari = await push_notif.ambil_dikabari(db)
    pesanan: list[dict] = []
    gagal = []
    for nama, fn in (("tiktok", _tiktok), ("shopee", _shopee)):
        try:
            pesanan += await fn(db, sejak, sampai)
        except Exception as e:  # noqa: BLE001 — satu marketplace gagal tidak menahan yang lain
            gagal.append(nama)
            _klien.pop(nama, None)
            logger.warning("Cek pesanan baru %s gagal: %s", nama, e)
    try:
        pesanan += await _lazada(db, sejak, sampai, dikabari or set())
    except Exception as e:  # noqa: BLE001
        gagal.append("lazada")
        _klien.pop("lazada", None)
        logger.warning("Cek pesanan baru lazada gagal: %s", e)

    STATUS.update(terakhir_cek=datetime.now(timezone.utc).isoformat(), terlihat=len(pesanan), gagal=gagal)
    if dikabari is None:
        await push_notif.tandai_dikabari(db, [f"{p['marketplace']}:{p['order_id']}" for p in pesanan])
        return {"aktif": True, "pertama": True, "gagal": gagal}
    hasil = await _kabari_yang_baru(db, pesanan)
    return {"aktif": True, "gagal": gagal, **hasil}


async def _kabari_yang_baru(db: AsyncSession, pesanan: list[dict]) -> dict:
    async with _KUNCI:
        dikabari = await push_notif.ambil_dikabari(db) or set()
        baru = [p for p in pesanan if f"{p['marketplace']}:{p['order_id']}" not in dikabari]
        if not baru:
            return {"baru": 0}
        hasil = await push_notif.kabari(db, baru)
    STATUS.update(terakhir_kabar=datetime.now(timezone.utc).isoformat(), terakhir_jumlah=len(baru))
    return {"baru": len(baru), **hasil}


# Status yang dilewati pesanan baru yang sudah dibayar (COD langsung ke sini). Status lain
# (dikirim, selesai, batal) dari pesanan lama tidak memicu panggilan API sama sekali.
WEBHOOK_STATUS = {"tiktok": {"ON_HOLD", "AWAITING_SHIPMENT"}, "shopee": {"READY_TO_SHIP"}}
WEBHOOK_UMUR_MAKS_DETIK = 86400


async def dari_webhook(db: AsyncSession, marketplace: str, shop_id: str, order_id: str) -> dict:
    if not push_notif.aktif():
        return {"aktif": False}
    if f"{marketplace}:{order_id}" in (await push_notif.ambil_dikabari(db) or set()):
        return {"baru": 0}
    if marketplace == "tiktok":
        from services.tiktok_client import TikTokClient
        from services.tiktok_sync import get_connected_shop_ids
        Client, ubah = TikTokClient, _dari_tiktok
    else:
        from services.shopee_client import ShopeeClient
        from services.shopee_sync import get_connected_shop_ids
        Client, ubah = ShopeeClient, _dari_shopee
    toko = await get_connected_shop_ids(db)
    # TikTok custom app menyimpan open_id, bukan shop_id webhook — tanpa kecocokan, coba semua toko.
    for shop in ([s for s in toko if s == shop_id] or toko):
        client = await Client.from_db(db, shop)
        async with client:
            orders = await client.get_order_details([order_id])
        if not orders:
            continue
        o = orders[0]
        if int(time.time()) - int(o.create_time or 0) > WEBHOOK_UMUR_MAKS_DETIK:
            return {"baru": 0, "lama": True}
        return await _kabari_yang_baru(db, [ubah(o)])
    return {"baru": 0, "tidak_ditemukan": True}

