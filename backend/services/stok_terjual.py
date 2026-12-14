"""
Segarkan stok listing yang BARU TERJUAL — pelengkap sinkron stok penuh.

Masalahnya: sinkron stok penuh mahal (TikTok 1 panggilan detail per produk,
Shopee 1 panggilan model per item) sehingga hanya jalan tiap 6 jam, sedangkan
pesanan masuk tiap 20 menit. Akibatnya kolom stok kanal di halaman Stok Produk
bisa tertinggal berjam-jam persis untuk SKU yang paling bergerak.

Penyegaran ini hanya menyentuh listing yang pesanannya baru masuk — biasanya
nol sampai beberapa listing per putaran — jadi biayanya kecil dan boleh ikut
tiap sinkron pesanan. Sinkron penuh tetap jalan 6 jam sekali untuk menangkap
perubahan yang TIDAK berasal dari penjualan (stok diubah manual di Seller
Center, listing baru, listing dibekukan).

Hanya kanal tempat pesanan itu terjadi yang disegarkan: penjualan di TikTok
tidak mengubah angka stok di Shopee (tiap marketplace hanya mengurangi stoknya
sendiri), jadi tidak ada gunanya ikut memanggil kanal lain.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import (
    CleanSales, LazadaStockSnapshot, ShopeeStockSnapshot, TikTokStockSnapshot,
)

logger = get_logger(__name__)


# Rem: lebih dari ini bukan lagi "beberapa pesanan baru" (mis. unggahan riwayat
# manual) — biarkan sinkron penuh 6 jam yang menanganinya daripada menembak
# ratusan panggilan API di tengah jadwal.
BATAS_LISTING = 80


async def _sku_terjual(db: AsyncSession, sejak: datetime, marketplace: str) -> list[str]:
    """seller_sku (huruf kecil) dari baris clean_sales yang MASUK sejak `sejak`.

    Memakai created_at, bukan paid_time: yang menandakan "stok baru berkurang
    dan snapshot kita sudah basi" adalah barisnya baru tercatat di sini.
    """
    rows = (await db.execute(
        select(distinct(func.lower(CleanSales.seller_sku)))
        .where(
            CleanSales.created_at >= sejak,
            CleanSales.marketplace == marketplace,
            CleanSales.seller_sku.isnot(None),
        )
    )).scalars().all()
    return [s for s in rows if s]


async def _segarkan_tiktok(db: AsyncSession, sejak: datetime) -> dict:
    from services.tiktok_inventory import refresh_produk

    product_ids = set((await db.execute(
        select(distinct(CleanSales.tiktok_product_id))
        .where(
            CleanSales.created_at >= sejak,
            CleanSales.marketplace == "tiktok",
            CleanSales.tiktok_product_id.isnot(None),
        )
    )).scalars().all())

    # Pesanan unggahan manual tidak membawa product_id — cari lewat seller_sku.
    sku = await _sku_terjual(db, sejak, "tiktok")
    if sku:
        product_ids |= set((await db.execute(
            select(distinct(TikTokStockSnapshot.tiktok_product_id))
            .where(func.lower(TikTokStockSnapshot.seller_sku).in_(sku))
        )).scalars().all())

    product_ids = {p for p in product_ids if p}
    if not product_ids:
        return {"produk": 0}
    if len(product_ids) > BATAS_LISTING:
        logger.info("Segar stok TikTok dilewati: %d produk > batas %d",
                    len(product_ids), BATAS_LISTING)
        return {"produk": len(product_ids), "dilewati": True}

    # Toko pemilik listing dibaca dari snapshot, bukan dari pesanan: pesanan
    # unggahan manual bisa tanpa shop_id.
    per_toko: dict[str, list[str]] = {}
    for shop_id, pid in (await db.execute(
        select(TikTokStockSnapshot.shop_id, TikTokStockSnapshot.tiktok_product_id)
        .where(TikTokStockSnapshot.tiktok_product_id.in_(product_ids))
        .distinct()
    )).all():
        if shop_id:
            per_toko.setdefault(shop_id, []).append(pid)

    total = 0
    for shop_id, ids in per_toko.items():
        try:
            hasil = await refresh_produk(db, shop_id, ids)
            total += hasil.get("total_skus", 0)
        except Exception as e:
            logger.warning("Segar stok TikTok shop=%s gagal: %s", shop_id, e)
    return {"produk": len(product_ids), "sku": total}


async def _segarkan_shopee(db: AsyncSession, sejak: datetime) -> dict:
    from services.shopee_inventory import refresh_item

    sku = await _sku_terjual(db, sejak, "shopee")
    if not sku:
        return {"item": 0}

    pasangan = (await db.execute(
        select(ShopeeStockSnapshot.shop_id, ShopeeStockSnapshot.shopee_item_id)
        .where(func.lower(ShopeeStockSnapshot.seller_sku).in_(sku))
        .distinct()
    )).all()
    if not pasangan:
        return {"item": 0}
    if len(pasangan) > BATAS_LISTING:
        logger.info("Segar stok Shopee dilewati: %d item > batas %d",
                    len(pasangan), BATAS_LISTING)
        return {"item": len(pasangan), "dilewati": True}

    per_toko: dict[str, list[int]] = {}
    for shop_id, item_id in pasangan:
        if shop_id and item_id:
            per_toko.setdefault(shop_id, []).append(int(item_id))

    total = 0
    for shop_id, ids in per_toko.items():
        try:
            hasil = await refresh_item(db, shop_id, ids)
            total += hasil.get("total_skus", 0)
        except Exception as e:
            logger.warning("Segar stok Shopee shop=%s gagal: %s", shop_id, e)
    return {"item": len(pasangan), "sku": total}


async def _segarkan_lazada(db: AsyncSession, sejak: datetime) -> dict:
    """Lazada tidak punya penyegaran sebagian — katalognya muat dalam satu-dua
    halaman /products/get, jadi sinkron penuhnya sudah lebih murah daripada
    memilih-milih listing."""
    from services.lazada_inventory import sync_lazada_inventory

    sku = await _sku_terjual(db, sejak, "lazada")
    if not sku:
        return {"toko": 0}
    shop_ids = [s for s in (await db.execute(
        select(distinct(LazadaStockSnapshot.shop_id))
        .where(func.lower(LazadaStockSnapshot.seller_sku).in_(sku))
    )).scalars().all() if s]

    total = 0
    for shop_id in shop_ids:
        try:
            hasil = await sync_lazada_inventory(db, shop_id)
            total += hasil.get("total_skus", 0)
        except Exception as e:
            logger.warning("Segar stok Lazada shop=%s gagal: %s", shop_id, e)
    return {"toko": len(shop_ids), "sku": total}


async def segarkan_stok_terjual(db: AsyncSession, sejak: datetime) -> dict:
    hasil = {
        "tiktok": await _segarkan_tiktok(db, sejak),
        "shopee": await _segarkan_shopee(db, sejak),
        "lazada": await _segarkan_lazada(db, sejak),
    }
    logger.info("Segar stok terjual: %s", hasil)
    return hasil
