"""
Panduan ukuran produk sebagai gambar — endpoint PUBLIK.

Lazada menarik gambar panduan ukuran lewat URL, jadi URL-nya harus bisa
diakses tanpa login: Lazada bukan pengguna yang bisa membawa token. Yang
dibuka di sini hanya ukuran produk yang memang sudah tertulis di deskripsi
toko dan terlihat semua pembeli — bukan data internal.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from config.logging_config import get_logger
from models.models import TikTokStockSnapshot

logger = get_logger(__name__)

router_public = APIRouter(prefix="/panduan-ukuran", tags=["panduan-ukuran"])


_UKURAN_MANUAL = re.compile(r"^([A-Za-z][A-Za-z ]{2,28})=(\d{1,3})$")


def ukuran_manual(teks: str | None) -> list[tuple[str, str]]:
    """'Lingkar Dada=110;Panjang Baju=50' → [(label, 'N cm')]. Hanya label & angka,
    maksimal 8 baris — gambar ini publik, jadi bukan tempat teks bebas."""
    hasil = []
    for bagian in (teks or "").split(";")[:8]:
        m = _UKURAN_MANUAL.match(bagian.strip())
        if m:
            hasil.append((m.group(1).strip(), f"{m.group(2)} cm"))
    return hasil


@router_public.get("/{kunci}.png")
async def panduan_ukuran_png(kunci: str, ukuran: str | None = Query(None, max_length=200),
                             db: AsyncSession = Depends(get_db)):
    from services.lazada_publish import _kunci as kunci_dari_sku
    from services.size_chart import baca_ukuran, gambar_png
    from services.tiktok_client import TikTokClient
    from services.tiktok_sync import get_connected_shop_ids

    kunci = (kunci or "").strip().lower()
    rows = (await db.execute(
        select(TikTokStockSnapshot.tiktok_product_id,
               TikTokStockSnapshot.seller_sku,
               TikTokStockSnapshot.product_name)
    )).all()
    cocok = [r for r in rows if kunci_dari_sku(r.seller_sku) == kunci]
    if not cocok:
        raise HTTPException(status_code=404, detail="Produk tidak ditemukan.")

    shop_ids = await get_connected_shop_ids(db)
    if not shop_ids:
        raise HTTPException(status_code=503, detail="TikTok belum terhubung.")
    client = await TikTokClient.from_db(db, shop_ids[0])
    await db.commit()
    async with client:
        detail = await client._get(
            f"/product/202309/products/{cocok[0].tiktok_product_id}", {})

    baris = baca_ukuran(str(detail.get("description") or "")) or ukuran_manual(ukuran)
    if not baris:
        # Gambar kosong lebih buruk daripada tidak ada gambar: Lazada akan
        # menerimanya dan pembeli melihat panduan ukuran yang tidak memuat
        # ukuran apa pun.
        raise HTTPException(
            status_code=422,
            detail="Deskripsi produk tidak memuat detail ukuran yang bisa dibaca.")

    png = gambar_png(str(detail.get("title") or cocok[0].product_name or ""), baris)
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})
