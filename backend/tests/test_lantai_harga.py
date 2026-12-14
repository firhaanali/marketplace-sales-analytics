"""K3: satu titik impas untuk semua jalur harga; flash tanpa HPP tidak dipotong (audit O1, W2)."""
from services.shopee_promo import peringatan_harga, reduction, titik_impas


def test_titik_impas_menutup_hpp_dan_biaya():
    impas = titik_impas(100_000, "tiktok")
    assert round(impas) == round(100_000 / 0.67)
    assert impas * (1 - 0.33) >= 100_000 - 1
    assert titik_impas(None, "shopee") is None


def test_peringatan_harga_manual():
    assert "HPP belum diisi" in peringatan_harga("Ixora", 150_000, None, "tiktok")
    assert "titik impas" in peringatan_harga("Ixora", 130_000, 100_000, "tiktok")
    assert peringatan_harga("Ixora", 160_000, 100_000, "tiktok") is None
    assert peringatan_harga("Ixora", None, 100_000, "lazada") is None


def test_reduction_tanpa_hpp_tidak_memotong():
    assert reduction(200_000, None, boost=5000) == 0
    assert reduction(200_000, 150_000) == 10_000
    assert reduction(200_000, 190_000) == 0
