import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.stock_sync import _nilai_sku, kunci_produk  # noqa: E402


def _k(stok, aktif=True, terkunci=0):
    return {"tersedia": stok - terkunci, "terkunci": terkunci, "total": stok, "aktif": aktif}


def test_kunci_produk_dari_sku():
    assert kunci_produk("Flamboyan-Ivory-XL", None) == "flamboyan"
    assert kunci_produk("freesia-merah-m", "Freesia Dress") == "freesia"


def test_kunci_produk_sku_teks_bebas():
    assert kunci_produk("alena dress coksu l", "ALENA DRESS") == "alena"
    assert kunci_produk("alena dress coksu xxl", "ALENA DRESS") == "alena"
    assert kunci_produk("callie set avocado xxxl", "Callie Set") == "callie"
    assert kunci_produk("callie set sage l", "Callie Set Princess Stretch") == "callie"
    assert (kunci_produk("orange + coksu", "[CUCI GUDANG] Cempaka x Rosella")
            == kunci_produk("bw + blue", "[CUCI GUDANG]  Cempaka x Rosella"))


def test_kunci_produk_cadangan_nama():
    assert kunci_produk("ab", "TOKO CONTOH Lotus Tunik | Premium") == "lotus"


def test_saran_stok_tertinggi_kanal_aktif():
    n = _nilai_sku({"tiktok": _k(70), "shopee": _k(0), "lazada": _k(65)})
    assert n["saran"] == 70
    assert n["selisih"] and n["habis_palsu"] and not n["satu_kanal"]


def test_kanal_nonaktif_tidak_menentukan_saran():
    n = _nilai_sku({"tiktok": _k(10), "shopee": _k(99, aktif=False)})
    assert n["saran"] == 10
    assert n["satu_kanal"] and not n["selisih"]


def test_selaras():
    n = _nilai_sku({"tiktok": _k(20), "shopee": _k(20)})
    assert n["saran"] == 20 and not n["selisih"] and not n["habis_palsu"]


def test_stok_terkunci_promo_bukan_selisih():
    # TikTok 10 dengan 8 terkunci flash sale, Shopee 10: barangnya sama-sama
    # 10 — bukan selisih, bukan habis. Dulu dibanding angka di luar promo (2).
    n = _nilai_sku({"tiktok": _k(10, terkunci=8), "shopee": _k(10)})
    assert n["saran"] == 10 and not n["selisih"] and not n["habis_palsu"]
    n = _nilai_sku({"tiktok": _k(10, terkunci=10), "shopee": _k(10)})
    assert not n["habis_palsu"]
