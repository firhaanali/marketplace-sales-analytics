"""Tandai baris snapshot stok yang listing-nya sudah tidak ada di marketplace.

Sync inventory hanya meng-upsert yang DIKEMBALIKAN API. Listing yang dihapus
(atau varian yang dibuang) tidak pernah dikembalikan lagi, sehingga barisnya
tertinggal selamanya dengan stok & status terakhir — dan tampil sebagai
stok "hantu", mis. Freesia lama yang sudah dihapus masih terbaca stok 70.

Baris tidak DIHAPUS: puluhan fitur membaca snapshot (harga, promo, kesehatan
listing) dan sebagian memakai ID-nya untuk pemetaan. Statusnya diganti
`TIDAK_ADA`, yang di mana pun bukan status aktif. Bila listing itu muncul lagi,
upsert berikutnya memulihkan statusnya sendiri.

Penandaan hanya berjalan bila pengambilan daftar listing LENGKAP, dan
dibatalkan bila jumlah listing terlihat kurang dari separuh yang tersimpan —
respons API yang terpotong tidak boleh membuat setengah katalog "hilang".
"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)

STATUS_TIDAK_ADA = "TIDAK_ADA"
_RASIO_MIN = 0.5


async def tandai_listing_hilang(
    db: AsyncSession,
    model,
    *,
    shop_id: str,
    kol_listing: str,
    kol_varian: str,
    listing_terlihat: set[str],
    varian_terlihat: dict[str, set[str]] | None = None,
) -> int:
    """Tandai baris toko `shop_id` yang tidak terlihat di pengambilan lengkap.

    - Listing (produk/item) yang tidak ada di `listing_terlihat` → semua
      variannya ditandai.
    - `varian_terlihat[listing]` (opsional) → varian yang tidak ada di
      listing yang detailnya berhasil diambil ikut ditandai. Listing yang
      detailnya gagal TIDAK dimasukkan ke sini, jadi variannya dibiarkan.

    Returns jumlah baris yang ditandai, atau -1 bila dibatalkan oleh pengaman.
    """
    c_listing = getattr(model, kol_listing)
    c_varian = getattr(model, kol_varian)
    rows = (await db.execute(
        select(c_varian, c_listing).where(
            model.shop_id == shop_id,
            model.status.is_distinct_from(STATUS_TIDAK_ADA),
        )
    )).all()
    if not rows:
        return 0

    tersimpan = {str(r[1]) for r in rows}
    if not listing_terlihat or len(listing_terlihat) < _RASIO_MIN * len(tersimpan):
        logger.warning(
            "Penandaan listing hilang %s shop=%s DIBATALKAN: terlihat %d dari %d tersimpan",
            model.__tablename__, shop_id, len(listing_terlihat), len(tersimpan))
        return -1

    varian_terlihat = varian_terlihat or {}
    hilang = []
    for vid, lid in rows:
        lid = str(lid)
        if lid not in listing_terlihat:
            hilang.append(vid)
        elif lid in varian_terlihat and str(vid) not in varian_terlihat[lid]:
            hilang.append(vid)
    if not hilang:
        return 0

    for i in range(0, len(hilang), 500):
        await db.execute(
            update(model).where(c_varian.in_(hilang[i:i + 500]))
            .values(status=STATUS_TIDAK_ADA)
        )
    logger.info("%s shop=%s: %d varian ditandai %s",
                model.__tablename__, shop_id, len(hilang), STATUS_TIDAK_ADA)
    return len(hilang)
