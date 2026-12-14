import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.stok_mati import kategori, saran_cairkan, umur_bucket  # noqa: E402


@pytest.mark.parametrize("terjual,harapan", [(0, "mati"), (0.0, "mati"), (1, "lambat"), (2.9, "lambat"),
                                             (3, None), (50, None)])
def test_kategori(terjual, harapan):
    assert kategori(terjual) == harapan


@pytest.mark.parametrize("hari,harapan", [(None, "belum_pernah_laku"), (10, "<90"), (89, "<90"), (90, "90-180"),
                                          (179, "90-180"), (180, "180-365"), (364, "180-365"), (365, ">365")])
def test_umur_bucket(hari, harapan):
    assert umur_bucket(hari) == harapan


def test_saran_cairkan_menutup_hpp_dan_fee():
    s = saran_cairkan(100_000, "mati")
    # lantai > HPP/(1-fee) karena ada laba minimum + buffer voucher
    assert s["shopee"] > 100_000 / (1 - 0.27)
    assert s["tiktok"] > s["shopee"]
    assert s["laba_min_pcs"] == 5000


def test_saran_tanpa_hpp_tidak_menebak():
    assert "HPP kosong" in saran_cairkan(None, "mati")["catatan"]


def test_tier_lambat_butuh_laba_lebih_besar_dari_mati():
    assert saran_cairkan(100_000, "lambat")["shopee"] > saran_cairkan(100_000, "mati")["shopee"]


def test_impas_di_bawah_harga_cairkan():
    s = saran_cairkan(100_000, "mati")
    assert s["impas_shopee"] < s["shopee"] and s["impas_tiktok"] < s["tiktok"]
    assert s["impas_shopee"] == round(100_000 / (1 - 0.27))


def test_potong_rugi_selisih_modal_dan_kas():
    from services.stok_mati import potong_rugi
    r = potong_rugi(10, 1_000_000, 400_000)
    assert r == {"unit": 10, "modal": 1_000_000, "kas_kembali": 400_000, "rugi": 600_000}


def test_saran_cairkan_ada_lazada():
    s = saran_cairkan(100_000, "mati")
    assert s["lazada"] > 0 and s["impas_lazada"] >= round(100_000 / (1 - 0.17))
