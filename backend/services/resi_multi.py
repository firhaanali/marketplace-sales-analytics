"""Resi lintas marketplace: daftar (belum diatur / siap cetak), dokumen PDF, atur pengiriman.

Semua baris memakai bentuk yang sama dengan TikTok (`/api/tiktok/resi/siap-cetak`) plus
`marketplace`, sehingga halaman Pesanan memperlakukan ketiganya sama.

Kunci paket:
- TikTok  : package_id TikTok.
- Shopee  : order_sn (satu pesanan = satu paket untuk toko ini).
- Lazada  : belum diatur → order_id (paket baru terbentuk saat dikemas);
            siap cetak   → package_id dari /order/items/get.

Menulis ke marketplace (atur pengiriman) hanya lewat `atur_*` dengan token konfirmasi yang
mengikat paket + statusnya + metodenya — pola yang sama dengan TikTok.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import logging
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings

logger = logging.getLogger(__name__)

METODE_SHOPEE = "pickup"
METODE_LAZADA = "dropship"   # satu-satunya nilai delivery_type yang diterima /order/fulfill/pack


def sidik(*bagian: str) -> str:
    pesan = "|".join(bagian).encode()
    return hmac.new(settings.JWT_SECRET.encode(), pesan, hashlib.sha256).hexdigest()[:20]


def _cari(d, kunci: str):
    if isinstance(d, dict):
        if kunci in d:
            return d[kunci]
        d = list(d.values())
    if isinstance(d, list):
        for x in d:
            v = _cari(x, kunci)
            if v is not None:
                return v
    return None


async def daftar_shopee(db: AsyncSession, hari: int) -> tuple[list, list, list]:
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    await db.commit()
    siap, belum, gagal = [], [], []
    sampai = int(datetime.now(timezone.utc).timestamp())
    sejak = sampai - min(hari, 15) * 86400   # get_order_list maks 15 hari per panggilan
    for shop_id in shop_ids:
        try:
            client = await ShopeeClient.from_db(db, shop_id)
            await db.commit()
            async with client:
                for status, ember in (("READY_TO_SHIP", belum), ("PROCESSED", siap)):
                    sns: list[str] = []
                    cursor = ""
                    while True:
                        p = {"time_range_field": "create_time", "time_from": sejak, "time_to": sampai,
                             "page_size": 100, "order_status": status}
                        if cursor:
                            p["cursor"] = cursor
                        r = (await client._get("/api/v2/order/get_order_list", p)).get("response") or {}
                        sns += [o["order_sn"] for o in r.get("order_list") or []]
                        if not r.get("more"):
                            break
                        cursor = r.get("next_cursor") or ""
                    for i in range(0, len(sns), 50):
                        for o in await client.get_order_details(sns[i:i + 50]):
                            ember.append({
                                "marketplace": "shopee", "order_id": o.order_sn, "package_id": o.order_sn,
                                "shop_id": str(shop_id), "toko": "Shopee",
                                "penerima": o.recipient_name or None, "kota": o.city or None,
                                "kurir": o.shipping_carrier or None, "resi": None,
                                "batas_kirim": (o.raw or {}).get("ship_by_date"),
                            })
        except Exception as e:
            await db.rollback()
            logger.warning("Resi Shopee %s gagal dibaca: %s", shop_id, e)
            gagal.append({"shop_id": str(shop_id), "toko": "Shopee", "galat": str(e)[:200]})
    return siap, belum, gagal


_LAZADA_SIAP = ("packed", "ready_to_ship")


async def daftar_lazada(db: AsyncSession, hari: int) -> tuple[list, list, list]:
    from services.lazada_client import LazadaClient
    from services.lazada_sync import get_connected_shop_ids

    shop_ids = await get_connected_shop_ids(db)
    await db.commit()
    siap, belum, gagal = [], [], []
    sejak = datetime.now(timezone(timedelta(hours=7))) - timedelta(days=hari)
    for shop_id in shop_ids:
        try:
            client = await LazadaClient.from_db(db, shop_id)
            await db.commit()
            async with client:
                for status in ("pending", *_LAZADA_SIAP):
                    async for o in client.iter_orders(created_after=sejak, status=status):
                        order_id = str(o.get("order_id") or o.get("order_number") or "")
                        items = await client.get_order_items(order_id)
                        it0 = items[0] if items else {}
                        alamat = o.get("address_shipping") or {}
                        baris = {
                            "marketplace": "lazada", "order_id": order_id, "shop_id": str(shop_id),
                            "toko": "Lazada",
                            "penerima": " ".join(filter(None, [alamat.get("first_name"), alamat.get("last_name")])) or None,
                            "kota": alamat.get("city") or None,
                            "kurir": it0.get("shipment_provider") or None,
                            "resi": it0.get("tracking_code") or None, "batas_kirim": None,
                        }
                        if status == "pending":
                            belum.append({**baris, "package_id": order_id})
                        elif it0.get("package_id"):
                            siap.append({**baris, "package_id": str(it0["package_id"])})
        except Exception as e:
            await db.rollback()
            logger.warning("Resi Lazada %s gagal dibaca: %s", shop_id, e)
            gagal.append({"shop_id": str(shop_id), "toko": "Lazada", "galat": str(e)[:200]})
    return siap, belum, gagal


async def baca_catatan(db: AsyncSession, kunci: list[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    if not kunci:
        return {}
    try:
        rows = (await db.execute(text(
            "SELECT marketplace, package_id, jumlah, terakhir_at, terakhir_oleh FROM resi_cetak "
            "WHERE package_id = ANY(:p)"), {"p": [k[1] for k in kunci]})).all()
    except Exception as e:   # tabel belum ada (migrasi belum jalan) — jangan jatuhkan daftar resi
        await db.rollback()
        logger.warning("resi_cetak tak terbaca: %s", e)
        return {}
    return {(r.marketplace, r.package_id): {
        "jumlah": r.jumlah, "terakhir_at": r.terakhir_at.isoformat() if r.terakhir_at else None,
        "oleh": r.terakhir_oleh} for r in rows}


async def catat_cetak(db: AsyncSession, paket: list[dict], oleh: str) -> None:
    for p in paket:
        await db.execute(text(
            "INSERT INTO resi_cetak (marketplace, package_id, order_id, shop_id, jumlah, pertama_at, terakhir_at, terakhir_oleh) "
            "VALUES (:m, :p, :o, :s, 1, now(), now(), :u) "
            "ON CONFLICT (marketplace, package_id) DO UPDATE SET jumlah = resi_cetak.jumlah + 1, "
            "terakhir_at = now(), terakhir_oleh = :u"),
            {"m": p["marketplace"], "p": p["package_id"], "o": p.get("order_id"), "s": p.get("shop_id"), "u": oleh})
    await db.commit()


async def batal_cetak(db: AsyncSession, marketplace: str, package_id: str) -> None:
    await db.execute(text("DELETE FROM resi_cetak WHERE marketplace = :m AND package_id = :p"),
                     {"m": marketplace, "p": package_id})
    await db.commit()


async def _unduh(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as h:
        r = await h.get(url)
        r.raise_for_status()
        return r.content


async def pdf_tiktok(db: AsyncSession, paket: list[dict]) -> list[bytes]:
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    utama = (await get_connected_shop_ids(db) or [None])[0]
    hasil = []
    for shop_id in {p.get("shop_id") for p in paket}:
        client = await TikTokClient.from_db(db, shop_id or utama)
        await db.commit()
        async with client:
            for p in [x for x in paket if x.get("shop_id") == shop_id]:
                d = await client._get(f"/fulfillment/202309/packages/{p['package_id']}/shipping_documents",
                                      {"document_type": "SHIPPING_LABEL", "document_size": "A6"})
                url = (d or {}).get("doc_url") or (d or {}).get("url")
                if not url:
                    raise ValueError(f"TikTok tidak memberi dokumen untuk paket {p['package_id']}")
                hasil.append(await _unduh(url))
    return hasil


async def pdf_shopee(db: AsyncSession, paket: list[dict]) -> list[bytes]:
    """create_shipping_document → tunggu READY → download (PDF). Tidak mengubah status pesanan;
    hanya bisa untuk pesanan yang sudah diatur (punya nomor resi)."""
    from services.shopee_client import ShopeeClient
    hasil = []
    for shop_id in {p.get("shop_id") for p in paket}:
        client = await ShopeeClient.from_db(db, shop_id)
        await db.commit()
        async with client:
            sns = [p["package_id"] for p in paket if p.get("shop_id") == shop_id]
            order_list = []
            for sn in sns:
                t = (await client._get("/api/v2/logistics/get_tracking_number", {"order_sn": sn})).get("response") or {}
                if not t.get("tracking_number"):
                    raise ValueError(f"Pesanan Shopee {sn} belum punya nomor resi, atur pengiriman dulu.")
                order_list.append({"order_sn": sn, "tracking_number": t["tracking_number"]})
            prm = (await client._post("/api/v2/logistics/get_shipping_document_parameter",
                                      {"order_list": [{"order_sn": sn} for sn in sns]})).get("response") or {}
            jenis = _cari(prm, "suggest_shipping_document_type") or "THERMAL_AIR_WAYBILL"
            await client._post("/api/v2/logistics/create_shipping_document",
                               {"order_list": [{**o, "shipping_document_type": jenis} for o in order_list]})
            for _ in range(15):
                r = (await client._post("/api/v2/logistics/get_shipping_document_result",
                                        {"order_list": [{"order_sn": sn, "shipping_document_type": jenis} for sn in sns]})
                     ).get("response") or {}
                status = {x.get("order_sn"): x.get("status") for x in r.get("result_list") or []}
                if any(s == "FAILED" for s in status.values()):
                    raise ValueError(f"Shopee gagal membuat dokumen: {r}")
                if status and all(s == "READY" for s in status.values()):
                    break
                await asyncio.sleep(1)
            else:
                raise ValueError("Dokumen Shopee belum siap setelah 15 detik, coba lagi.")
            hasil.append(await client._post_raw("/api/v2/logistics/download_shipping_document",
                                                {"shipping_document_type": jenis,
                                                 "order_list": [{"order_sn": sn} for sn in sns]}))
    return hasil


async def pdf_lazada(db: AsyncSession, paket: list[dict]) -> list[bytes]:
    from services.lazada_client import LazadaClient
    hasil = []
    for shop_id in {p.get("shop_id") for p in paket}:
        client = await LazadaClient.from_db(db, shop_id)
        await db.commit()
        async with client:
            ids = [p["package_id"] for p in paket if p.get("shop_id") == shop_id]
            for i in range(0, len(ids), 20):
                d = await client._request("/order/package/document/get", {"getDocumentReq": json.dumps({
                    "doc_type": "PDF", "packages": [{"package_id": x} for x in ids[i:i + 20]],
                    "print_item_list": False})}, method="POST")
                url = _cari(d, "pdf_url")
                if not url:
                    raise ValueError(f"Lazada tidak memberi dokumen: {str(d)[:200]}")
                hasil.append(await _unduh(url))
    return hasil


def gabung_pdf(berkas: list[bytes]) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    for b in berkas:
        for hal in PdfReader(io.BytesIO(b)).pages:
            w.add_page(hal)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


async def dokumen(db: AsyncSession, paket: list[dict]) -> bytes:
    berkas: list[bytes] = []
    for mp, fn in (("tiktok", pdf_tiktok), ("shopee", pdf_shopee), ("lazada", pdf_lazada)):
        bagian = [p for p in paket if p["marketplace"] == mp]
        if bagian:
            berkas += await fn(db, bagian)
    return gabung_pdf(berkas)


def _pilih_jemput(prm: dict) -> dict | None:
    alamat = (prm.get("pickup") or {}).get("address_list") or []
    alamat = sorted(alamat, key=lambda a: ("pickup_address" not in (a.get("address_flag") or []),
                                           "default_address" not in (a.get("address_flag") or [])))
    for a in alamat:
        slot = a.get("time_slot_list") or []
        if slot:
            return {"address_id": a["address_id"], "pickup_time_id": slot[0].get("pickup_time_id"),
                    "alamat": ", ".join(filter(None, [a.get("address"), a.get("city")])),
                    "waktu": slot[0].get("time_text") or slot[0].get("date")}
    return None


async def _baca_shopee(client, order_sn: str) -> dict:
    detail = await client.get_order_details([order_sn])
    o = detail[0] if detail else None
    prm = (await client._get("/api/v2/logistics/get_shipping_parameter", {"order_sn": order_sn})).get("response") or {}
    jemput = _pilih_jemput(prm)
    status = o.order_status if o else None
    alasan = None
    if status != "READY_TO_SHIP":
        alasan = f"Status pesanan {status or '?'}, hanya READY_TO_SHIP yang bisa diatur."
    elif "pickup" not in (prm.get("info_needed") or {}):
        alasan = "Kurir pesanan ini tidak menyediakan jemput, atur lewat Seller Center."
    elif not jemput:
        alasan = "Tidak ada slot jemput dari Shopee saat ini."
    return {"status": status, "kurir": o.shipping_carrier if o else None,
            "batas_kirim": (o.raw or {}).get("ship_by_date") if o else None,
            "jemput": jemput, "alasan_tolak": alasan}


def _token_shopee(order_sn: str, b: dict) -> str:
    j = b.get("jemput") or {}
    return sidik("shopee", order_sn, b.get("status") or "", METODE_SHOPEE,
                 str(j.get("address_id")), str(j.get("pickup_time_id")))


async def atur_shopee_pratinjau(db: AsyncSession, order_sn: str, shop_id: str) -> dict:
    from services.shopee_client import ShopeeClient
    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    async with client:
        b = await _baca_shopee(client, order_sn)
    return {"status_paket": b["status"], "kurir": b["kurir"], "batas_kirim": b["batas_kirim"],
            "pesanan": [order_sn], "opsi": (b["jemput"] or {}).get("waktu"),
            "alamat_jemput": (b["jemput"] or {}).get("alamat"),
            "dapat_diatur": b["alasan_tolak"] is None, "alasan_tolak": b["alasan_tolak"],
            "konfirmasi": _token_shopee(order_sn, b) if b["alasan_tolak"] is None else None}


async def atur_shopee_eksekusi(db: AsyncSession, order_sn: str, shop_id: str, konfirmasi: str) -> dict:
    from services.shopee_client import ShopeeClient
    client = await ShopeeClient.from_db(db, shop_id)
    await db.commit()
    async with client:
        b = await _baca_shopee(client, order_sn)
        if b["alasan_tolak"]:
            raise ValueError(b["alasan_tolak"])
        if not hmac.compare_digest(konfirmasi, _token_shopee(order_sn, b)):
            raise PermissionError("Kondisi pesanan berubah sejak pratinjau, ulangi pratinjau.")
        j = b["jemput"]
        balasan = await client._post("/api/v2/logistics/ship_order", {
            "order_sn": order_sn, "pickup": {"address_id": j["address_id"], "pickup_time_id": j["pickup_time_id"]}})
        sesudah = await client.get_order_details([order_sn])
        resi = ((await client._get("/api/v2/logistics/get_tracking_number", {"order_sn": order_sn}))
                .get("response") or {}).get("tracking_number")
    return {"sebelum": b["status"], "sesudah": sesudah[0].order_status if sesudah else None,
            "resi": resi or None, "balasan": str(balasan)[:300]}


async def _baca_lazada(client, order_id: str) -> dict:
    items = await client.get_order_items(order_id)
    pending = [str(i["order_item_id"]) for i in items if str(i.get("status")) in ("pending", "repacked")]
    status = ",".join(sorted({str(i.get("status")) for i in items})) or None
    alasan = None if pending else f"Status item {status or '?'}, hanya pending yang bisa dikemas."
    return {"status": status, "item": pending, "kurir": (items[0].get("shipment_provider") if items else None),
            "alasan_tolak": alasan}


def _token_lazada(order_id: str, b: dict) -> str:
    return sidik("lazada", order_id, b.get("status") or "", METODE_LAZADA, ",".join(b["item"]))


async def atur_lazada_pratinjau(db: AsyncSession, order_id: str, shop_id: str) -> dict:
    from services.lazada_client import LazadaClient
    client = await LazadaClient.from_db(db, shop_id)
    await db.commit()
    async with client:
        b = await _baca_lazada(client, order_id)
    return {"status_paket": b["status"], "kurir": b["kurir"], "batas_kirim": None, "pesanan": [order_id],
            "opsi": f"{len(b['item'])} item dikemas lalu siap kirim",
            "dapat_diatur": b["alasan_tolak"] is None, "alasan_tolak": b["alasan_tolak"],
            "konfirmasi": _token_lazada(order_id, b) if b["alasan_tolak"] is None else None}


async def atur_lazada_eksekusi(db: AsyncSession, order_id: str, shop_id: str, konfirmasi: str) -> dict:
    from services.lazada_client import LazadaClient
    client = await LazadaClient.from_db(db, shop_id)
    await db.commit()
    async with client:
        b = await _baca_lazada(client, order_id)
        if b["alasan_tolak"]:
            raise ValueError(b["alasan_tolak"])
        if not hmac.compare_digest(konfirmasi, _token_lazada(order_id, b)):
            raise PermissionError("Kondisi pesanan berubah sejak pratinjau, ulangi pratinjau.")
        kemas = await client._request("/order/fulfill/pack", {"packReq": json.dumps({
            "pack_order_list": [{"order_id": order_id, "order_item_list": b["item"]}],
            "delivery_type": METODE_LAZADA, "shipping_allocate_type": "TFS"})}, method="POST")
        package_id = _cari(kemas, "package_id")
        if not package_id:
            raise ValueError(f"Lazada tidak mengembalikan package_id: {str(kemas)[:200]}")
        rts = await client._request("/order/package/rts", {"readyToShipReq": json.dumps({
            "packages": [{"package_id": str(package_id)}]})}, method="POST")
        sesudah = await _baca_lazada(client, order_id)
        items = await client.get_order_items(order_id)
    return {"sebelum": b["status"], "sesudah": sesudah["status"],
            "resi": (items[0].get("tracking_code") if items else None) or _cari(kemas, "tracking_number"),
            "package_id": str(package_id), "balasan": str(rts)[:300]}
