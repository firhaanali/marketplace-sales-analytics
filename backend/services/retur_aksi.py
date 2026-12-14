"""Setujui / sanggah retur pembeli langsung ke marketplace (dipicu dari Scan Resi).

Bentuk API diambil dari probe baca 22 Nov 2026 (bukan ingatan):
- TikTok: `seller_next_action_response[].action` menentukan keputusan. SELLER_RESPOND_RECEIVE_PACKAGE
  -> APPROVE/REJECT_RECEIVED_PACKAGE; alasan tolak dari GET /return_refund/202309/reject_reasons.
- Shopee: retur status PROCESSING dengan return_seller_due_date; setujui = /returns/confirm,
  sanggah = /returns/dispute (alasan dari /returns/get_return_dispute_reason, email wajib).
Setiap aksi MENULIS ke uang refund: hanya superadmin, konfirmasi di layar, audit + Telegram,
lalu status dibaca ulang dari marketplace.
"""
from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import ReturnRequest

KEPUTUSAN_TIKTOK = {
    "SELLER_RESPOND_RECEIVE_PACKAGE": ("APPROVE_RECEIVED_PACKAGE", "REJECT_RECEIVED_PACKAGE"),
    "SELLER_RESPOND_RETURN": ("APPROVE_RETURN", "REJECT_RETURN"),
    "SELLER_RESPOND_REFUND": ("APPROVE_REFUND", "REJECT_REFUND"),
}


class AksiDitolak(Exception):
    pass


def keputusan_tiktok(aksi: list[dict] | None, setuju: bool) -> str | None:
    for a in aksi or []:
        pasangan = KEPUTUSAN_TIKTOK.get(str(a.get("action") or ""))
        if pasangan:
            return pasangan[0 if setuju else 1]
    return None


async def _klien_tiktok(db: AsyncSession, return_id: str):
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids
    for sid in await get_connected_shop_ids(db):
        client = await TikTokClient.from_db(db, sid)
        async with client:
            d = await client._post("/return_refund/202309/returns/search", {"return_ids": [return_id]},
                                   {"page_size": 1})
        r = ((d or {}).get("return_orders") or [None])[0]
        if r:
            return client, r
    raise AksiDitolak("Retur tidak ditemukan di toko TikTok terhubung.")


async def _klien_shopee(db: AsyncSession):
    from services.shopee_client import ShopeeClient
    from services.shopee_sync import get_connected_shop_ids
    ids = await get_connected_shop_ids(db)
    if not ids:
        raise AksiDitolak("Shopee belum terhubung.")
    return await ShopeeClient.from_db(db, ids[0])


def alasan_shopee(x) -> dict | None:
    """Alasan sengketa Shopee: hanya nomor (dispute_reason) + syarat bukti (evidence_module_list).
    Alasan yang wajib foto ditandai supaya tombol kirim menunggu foto terlampir."""
    if not isinstance(x, dict):
        return None
    kode = next((x[k] for k in ("dispute_reason", "reason_id", "dispute_reason_id", "id")
                 if x.get(k) is not None and not isinstance(x.get(k), (dict, list))), None)
    if kode is None:
        return None
    modul = x.get("evidence_module_list") or []
    syarat = [str(m.get("requirement", "")).strip() for m in modul if isinstance(m, dict)]
    wajib = any(isinstance(m, dict) and m.get("is_required") for m in modul)
    teks = x.get("reason_text") or x.get("dispute_reason_text") or (
        f"Alasan {kode}: " + "; ".join(syarat) if syarat else f"Alasan {kode} (tanpa syarat bukti)")
    return {"kode": str(kode), "teks": str(teks), "wajib_foto": wajib}


async def pilihan(db: AsyncSession, marketplace: str, return_sn: str) -> dict:
    if marketplace == "tiktok":
        client, r = await _klien_tiktok(db, return_sn)
        aksi = r.get("seller_next_action_response") or []
        async with client:
            alasan = await client._get("/return_refund/202309/reject_reasons", {"return_or_cancel_id": return_sn})
        return {"status": r.get("return_status"), "bisa": keputusan_tiktok(aksi, True) is not None,
                "tenggat": (aksi[0].get("deadline") if aksi else None),
                "alasan": [{"kode": a.get("name"), "teks": a.get("text")} for a in (alasan or {}).get("reasons") or []],
                "perlu_email": False}
    client = await _klien_shopee(db)
    async with client:
        d = await client._get("/api/v2/returns/get_return_detail", {"return_sn": return_sn})
        r = (d or {}).get("response") or d or {}
        try:
            a = await client._get("/api/v2/returns/get_return_dispute_reason", {"return_sn": return_sn})
            daftar = ((a or {}).get("response") or a or {}).get("dispute_reason_list") or []
        except Exception as e:  # noqa: BLE001 — tampilkan, jangan menebak alasan
            daftar, galat = [], str(e)[:200]
        else:
            galat = None
    return {"status": r.get("status"), "bisa": r.get("status") in ("REQUESTED", "PROCESSING"),
            "tenggat": r.get("return_seller_due_date") or r.get("due_date"),
            "alasan": [a for a in (alasan_shopee(x) for x in daftar) if a],
            "galat_alasan": galat, "perlu_email": True}


async def _catat_status(db: AsyncSession, marketplace: str, return_sn: str, status: str | None) -> None:
    if status:
        await db.execute(update(ReturnRequest)
                         .where(ReturnRequest.marketplace == marketplace, ReturnRequest.return_sn == return_sn)
                         .values(status=status))
        await db.commit()


MIME_BUKTI = {"image/jpeg", "image/png", "image/webp"}
MAKS_BUKTI = 5 * 1024 * 1024


async def unggah_bukti_tiktok(db: AsyncSession, return_id: str, data: bytes, nama: str, mime: str) -> dict:
    if mime not in MIME_BUKTI:
        raise AksiDitolak("Foto harus JPG, PNG, atau WEBP.")
    if len(data) > MAKS_BUKTI:
        raise AksiDitolak("Foto maksimal 5 MB.")
    client, _ = await _klien_tiktok(db, return_id)
    async with client:
        g = await client.unggah_gambar(data, nama, mime)
    if not g.get("uri"):
        raise AksiDitolak("TikTok tidak mengembalikan id gambar.")
    return {"image_id": g["uri"], "mime_type": mime, "width": int(g.get("width") or 0),
            "height": int(g.get("height") or 0), "url": g.get("url")}


def url_gambar_shopee(d: dict) -> str | None:
    for info in (((d or {}).get("response") or {}).get("image_info_list") or []):
        daftar = ((info or {}).get("image_info") or {}).get("image_url_list") or []
        urut = sorted(daftar, key=lambda u: (u or {}).get("image_url_region") != "ID")
        for u in urut:
            if (u or {}).get("image_url"):
                return str(u["image_url"])
    return None


async def unggah_bukti_shopee(db: AsyncSession, data: bytes, nama: str, mime: str) -> dict:
    """Unggah satu foto bukti ke media space Shopee (jalur yang sama dengan terbit listing);
    URL-nya dikirim di /returns/dispute `images`. Tidak mengubah apa pun di toko."""
    if mime not in MIME_BUKTI:
        raise AksiDitolak("Foto harus JPG, PNG, atau WEBP.")
    if len(data) > MAKS_BUKTI:
        raise AksiDitolak("Foto maksimal 5 MB.")
    client = await _klien_shopee(db)
    async with client:
        d = await client._post_file("/api/v2/media_space/upload_image",
                                    {"image": (nama or "bukti.jpg", data, mime)}, {"scene": "normal"})
    url = url_gambar_shopee(d)
    if not url:
        raise AksiDitolak("Shopee tidak mengembalikan URL gambar.")
    return {"url": url}


async def jalankan(db: AsyncSession, marketplace: str, return_sn: str, setuju: bool,
                   alasan: str | None = None, catatan: str | None = None, email: str | None = None,
                   gambar: list[dict] | None = None) -> dict:
    if not setuju and not alasan:
        raise AksiDitolak("Pilih alasan sanggah.")
    if marketplace == "tiktok":
        client, r = await _klien_tiktok(db, return_sn)
        keputusan = keputusan_tiktok(r.get("seller_next_action_response"), setuju)
        if not keputusan:
            raise AksiDitolak(f"Retur ini sedang tidak menunggu tindakan penjual (status {r.get('return_status')}).")
        async with client:
            if setuju:
                await client._post(f"/return_refund/202309/returns/{return_sn}/approve", {"decision": keputusan})
            else:
                body = {"decision": keputusan, "reject_reason": alasan}
                if catatan:
                    body["comment"] = catatan[:500]
                if gambar:
                    body["images"] = [{k: g[k] for k in ("image_id", "mime_type", "width", "height")}
                                      for g in gambar[:5]]
                await client._post(f"/return_refund/202309/returns/{return_sn}/reject", body)
        _, baru = await _klien_tiktok(db, return_sn)
        status = baru.get("return_status")
    elif marketplace == "shopee":
        client = await _klien_shopee(db)
        async with client:
            if setuju:
                await client._post("/api/v2/returns/confirm", {"return_sn": return_sn})
            else:
                if not email:
                    raise AksiDitolak("Shopee mewajibkan email untuk sanggahan.")
                await client._post("/api/v2/returns/dispute", {
                    "return_sn": return_sn, "email": email, "dispute_reason": int(alasan),
                    "dispute_text_reason": (catatan or "")[:500],
                    "images": [g["url"] for g in (gambar or [])[:5] if g.get("url")]})
            d = await client._get("/api/v2/returns/get_return_detail", {"return_sn": return_sn})
        status = ((d or {}).get("response") or d or {}).get("status")
    else:
        raise AksiDitolak("Marketplace tidak didukung.")
    await _catat_status(db, marketplace, return_sn, status)
    return {"status": status}
