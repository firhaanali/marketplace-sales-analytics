from config.settings import settings
from services.harga_tangga import bulatkan_terdekat, harga_tangga, putuskan


def _p(**k):
    d = dict(rung=0, umpan=149900.0, sekarang=149900.0, terjual=0, hari=1.0,
             tiktok=149900.0, coret=370000.0, hpp=90000.0, stok=100)
    d.update(k)
    return putuskan(**d)


def test_pembulatan_ke_akhiran_900_terdekat():
    assert bulatkan_terdekat(157395) == 156900
    assert bulatkan_terdekat(157900) == 157900
    assert bulatkan_terdekat(158000) == 157900
    assert bulatkan_terdekat(164890) == 164900


def test_harga_tangga_dari_umpan_naik_monoton_dan_tidak_melewati_15_persen():
    h = [harga_tangga(149900, i) for i in range(4)]
    assert h == [149900, 156900, 164900, 171900]
    assert h == sorted(h) and h[-1] <= 149900 * 1.15


def test_naik_setelah_10_unit_terjual():
    r = _p(terjual=10)
    assert r["aksi"] == "naik" and r["rung"] == 1 and r["harga"] == 156900


def test_tahan_bila_belum_cukup_terjual():
    assert _p(terjual=9)["aksi"] == "tahan"


def test_tidak_naik_melewati_batas_tiktok_plus_15_persen():
    # TikTok 95.000 → batas atas 109.250; tangga 2 dari umpan 100.000 = 109.900 (> batas) → tahan
    r = _p(umpan=100000, sekarang=104900, rung=1, terjual=10, tiktok=95000, hpp=40000, coret=300000)
    assert r["aksi"] == "tahan" and "batas atas" in r["alasan"]


def test_tidak_melewati_tangga_maksimum():
    assert _p(rung=settings.HARGA_TANGGA_MAKS, sekarang=171900, umpan=149900, terjual=50)["aksi"] == "tahan"


def test_turun_satu_tangga_bila_sepi_7_hari():
    r = _p(rung=2, sekarang=164900, terjual=0, hari=7.5)
    assert r["aksi"] == "turun" and r["rung"] == 1 and r["harga"] == 156900


def test_tidak_turun_bila_masih_ada_penjualan_atau_belum_7_hari():
    assert _p(rung=2, sekarang=164900, terjual=3, hari=9)["aksi"] == "tahan"
    assert _p(rung=2, sekarang=164900, terjual=0, hari=3)["aksi"] == "tahan"


def test_stok_nol_tahan():
    assert _p(stok=0, terjual=99)["aksi"] == "tahan"


def test_turun_ke_batas_bila_harga_tiktok_turun():
    # TikTok jadi 100.000 (batas 115.000) padahal Lazada 164.900 → turun ke tangga yang masih ≤ batas
    r = _p(umpan=100000, sekarang=164900, rung=3, tiktok=100000, hpp=40000, coret=300000)
    assert r["aksi"] == "turun" and r["harga"] <= 115000


def test_lantai_margin_mencegah_harga_terlalu_rendah():
    # HPP 90.000 → lantai ±113.900; turun ke tangga 0 = 100.000 di bawah lantai → tahan
    r = _p(umpan=100000, sekarang=105900, rung=1, terjual=0, hari=8, tiktok=100000, hpp=90000, coret=300000)
    assert r["aksi"] == "tahan"
