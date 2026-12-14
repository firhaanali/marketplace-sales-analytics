"""
Harga yang BENAR-BENAR berlaku hari ini per SKU — bukan harga listing.

Harga di katalog TikTok adalah jangkar yang digelembungkan; yang dibayar pembeli
adalah harga listing dikurangi tumpukan promo yang sedang jalan. Sebagian promo
itu bahkan bukan buatan seller: TikTok menjalankan `SmartAuto_*` sendiri yang
memotong harga produk tertentu.

Akibatnya penilaian untung-rugi yang memakai harga listing bisa terbalik total.
Flamboyan, 6 Okt 2026: listing Rp370.000 (terlihat sangat sehat), voucher SmartAuto
memotong Rp293.070, harga efektif Rp76.930 — di bawah HPP Rp90.000.

Hanya TikTok. Promo Shopee belum menyimpan daftar produk (`synced_products`
kosong untuk semua barisnya), jadi marketplace lain mengembalikan peta kosong
dan pemanggil jatuh kembali ke harga listing.
"""
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)


def _angka(v) -> float | None:
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


async def harga_efektif_map(db: AsyncSession, marketplace: str = "tiktok",
                            termasuk_voucher: bool = True, termasuk_flash: bool = True) -> dict[str, float]:
    """Peta `seller_sku` → harga terendah yang sedang berlaku.

    TikTok: hanya SKU yang tersentuh promo aktif yang muncul; sisanya tidak ada di peta
    sehingga pemanggil memakai harga listing apa adanya.
    Shopee/Lazada: harga aktif listing dari snapshot (Shopee `price` = current_price sesudah
    diskon; Lazada menyimpan special_price di `original_price`) → harga terendah per SKU.
    """
    if marketplace in ("shopee", "lazada"):
        tabel, aktif = {"shopee": ("shopee_stock_snapshot", "NORMAL"),
                        "lazada": ("lazada_stock_snapshot", "active")}[marketplace]
        rows = (await db.execute(text(f"""
            select seller_sku, min(least(nullif(price, 0), nullif(original_price, 0))) as harga
            from {tabel}
            where seller_sku is not null and status = :aktif
            group by seller_sku
        """), {"aktif": aktif})).all()
        return {r.seller_sku: float(r.harga) for r in rows if r.harga}
    if marketplace != "tiktok":
        return {}

    snap = (await db.execute(text("""
        select tiktok_sku_id::text   as sku_id,
               tiktok_product_id::text as produk_id,
               seller_sku,
               price
        from tiktok_stock_snapshot
        where seller_sku is not null
    """))).all()
    if not snap:
        return {}

    sku_ke_seller = {r.sku_id: r.seller_sku for r in snap}
    produk_ke_seller: dict[str, list[str]] = {}
    harga_listing: dict[str, float] = {}
    for r in snap:
        produk_ke_seller.setdefault(r.produk_id, []).append(r.seller_sku)
        h = _angka(r.price)
        if h is not None:
            harga_listing[r.seller_sku] = min(harga_listing.get(r.seller_sku, h), h)

    now = datetime.now(timezone.utc)
    promos = (await db.execute(text("""
        select nama, synced_products
        from promotions
        where marketplace = 'tiktok'
          and is_active
          and mulai_at <= :now and berakhir_at >= :now
          and jsonb_array_length(coalesce(synced_products, '[]'::jsonb)) > 0
          and (:flash or tipe <> 'flash_sale')
    """), {"now": now, "flash": termasuk_flash})).all()

    efektif: dict[str, float] = {}

    def _pasang(seller_sku: str | None, harga: float | None) -> None:
        if not seller_sku or harga is None:
            return
        efektif[seller_sku] = min(efektif.get(seller_sku, harga), harga)

    for p in promos:
        for entri in (p.synced_products or []):
            if not isinstance(entri, dict):
                continue

            # Bentuk 1 — activity (flash sale / diskon / harga tetap):
            # harga akhir per SKU sudah pasti, pakai langsung.
            for s in (entri.get("skus") or []):
                if not isinstance(s, dict):
                    continue
                harga = _angka((s.get("activity_price") or {}).get("amount"))
                _pasang(sku_ke_seller.get(str(s.get("tiktok_sku_id") or "")), harga)

            # Product-level activity (e.g. DISKON TETAP set per product): one price for every SKU.
            # Missing this left Yarrow/Edelweis at their crossed-out listing price.
            harga_produk = _angka((entri.get("activity_price") or {}).get("amount"))
            if harga_produk is not None:
                for seller_sku in produk_ke_seller.get(
                        str(entri.get("tiktok_product_id") or ""), []):
                    _pasang(seller_sku, harga_produk)

            # Bentuk 2 — voucher: potongan Rupiah yang berlaku untuk SELURUH SKU
            # produk itu, jadi dasarnya harga listing masing-masing SKU.
            potongan = _angka(entri.get("potongan")) if termasuk_voucher else None
            if potongan is not None:
                for seller_sku in produk_ke_seller.get(
                        str(entri.get("tiktok_product_id") or ""), []):
                    dasar = harga_listing.get(seller_sku)
                    if dasar is not None:
                        _pasang(seller_sku, max(0.0, dasar - potongan))

    logger.info("Harga efektif %s: %d SKU tersentuh promo aktif dari %d promo",
                marketplace, len(efektif), len(promos))
    return efektif
