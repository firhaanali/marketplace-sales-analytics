from services.distribusi_fee import harga_aman, persentil, ringkas_fee


def test_persentil_dasar():
    assert persentil([], 90) is None
    assert persentil([1, 2, 3, 4, 5], 50) == 3
    assert persentil([1, 2, 3, 4, 5], 100) == 5


def test_ringkas_fee_menghitung_sebaran_dan_tertimbang():
    b = [{"net_sales": 100, "total_fee": 20, "platform": 20, "affiliate": 0},
         {"net_sales": 100, "total_fee": 40, "platform": 25, "affiliate": 15}]
    r = ringkas_fee(b)
    assert r["n"] == 2 and r["tertimbang_pct"] == 30.0
    assert r["total_pct"]["maks"] == 40.0 and r["porsi_ada_afiliasi"] == 50.0
    assert ringkas_fee([]) == {"n": 0}


def test_harga_aman_menjaga_margin_pada_potongan_terburuk():
    # HPP 53.000, potongan 45%, margin 10% → 53.000 / 0,45 = 117.778 → 117.778 dibulatkan ke atas
    h = harga_aman(53000, 45, 10)
    assert h >= 117778 and h - 117778 <= 1
    assert harga_aman(53000, 95, 10) == 0      # potongan + margin ≥ 100% → tak ada harga aman
