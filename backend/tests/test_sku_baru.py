"""New products from orders: Master SKU registration and the once-per-product HPP alert."""
from datetime import datetime, timezone
from types import SimpleNamespace as R

from services.sku_baru import kelompokkan, nama_produk, pesan, pilih_baru


def test_product_name_comes_from_the_listing_title():
    assert nama_produk("TOKO CONTOH Azalea | Setelan Atasan & Celana Panjang", "Azalea-Maho-110") == "Azalea"
    assert nama_produk("TOKO CONTOH Oleander | Mukena", "mim-putih") == "Oleander"
    assert nama_produk(None, "Azalea-Maho-110") == "Azalea"
    assert nama_produk("", "") == "Tanpa nama"


def test_only_unknown_skus_are_registered_once_whatever_the_letter_case():
    baris = [R(seller_sku="Azalea-Maho-110", judul="TOKO CONTOH Azalea | Setelan", variasi="Mahogany, LD 110"),
             R(seller_sku="azalea-maho-110", judul="TOKO CONTOH Azalea | Setelan", variasi=None),   # same SKU, other channel
             R(seller_sku="Aster-Nude", judul="TOKO CONTOH Aster | Gamis", variasi=None),         # registered
             R(seller_sku="aster-nude-s", judul="TOKO CONTOH Aster | Gamis", variasi=None),       # an alias
             R(seller_sku="  ", judul="x", variasi=None)]
    baru = pilih_baru(baris, {"aster-nude", "aster-nude-s"})
    assert baru == [{"seller_sku": "Azalea-Maho-110", "nama_produk": "Azalea", "variasi": "Mahogany, LD 110"}]


def test_alert_groups_skus_per_product():
    t1, t2 = datetime(2026, 12, 13, 11, 58, tzinfo=timezone.utc), datetime(2026, 12, 13, 12, 8, tzinfo=timezone.utc)
    produk = kelompokkan([
        R(marketplace="tiktok", seller_sku="Azalea-Maho-110", judul="TOKO CONTOH Azalea | Setelan", pcs=5, pertama=t2),
        R(marketplace="tiktok", seller_sku="Azalea-Black-120", judul="TOKO CONTOH Azalea | Setelan", pcs=4, pertama=t1),
        R(marketplace="shopee", seller_sku="Magnolia-Putih", judul="TOKO CONTOH Magnolia | Kemeja", pcs=1, pertama=t2)])
    assert [(p["nama"], p["pcs"], len(p["sku"])) for p in produk] == [("Azalea", 9, 2), ("Magnolia", 1, 1)]
    assert produk[0]["pertama"] == t1
    teks = pesan(produk)
    assert "• Azalea: 9 pcs sejak 13 Des 2026 pukul 18.58 WIB, 2 SKU di TikTok" in teks
    assert "Master Data, tab HPP" in teks
