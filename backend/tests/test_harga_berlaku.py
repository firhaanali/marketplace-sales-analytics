from datetime import datetime, timedelta, timezone

from services.harga_berlaku import (bangun_lapisan, catatan, jenis_lapisan,
                                    klasifikasi, nilai_produk)

NOW = datetime(2026, 10, 28, 3, 0, tzinfo=timezone.utc)


def _promo(pid, nama, tipe, harga, mulai_jam=-2, akhir_jam=10, sku=None, nonaktif=False):
    prod = {"tiktok_product_id": pid}
    if sku:
        prod["skus"] = [{"tiktok_sku_id": sku, "activity_price": {"amount": str(harga)}}]
    else:
        prod["activity_price"] = {"amount": str(harga)}
    return {"id": 1, "nama": nama, "tipe": tipe, "diskon_pct": None, "diskon_nominal": None,
            "min_belanja": None, "mulai_at": NOW + timedelta(hours=mulai_jam),
            "berakhir_at": NOW + timedelta(hours=akhir_jam), "synced_products": [prod],
            "nonaktif": nonaktif}


def test_jenis():
    assert jenis_lapisan("flash_sale", "SmartAuto_FlashDeal_x") == "flash_smart"
    assert jenis_lapisan("diskon", "DISKON TETAP") == "diskon_tetap"
    assert jenis_lapisan("campaign", "Beli Banyak 23/05 _smart") == "campaign_smart"


def test_flash_menang_atas_diskon_tetap():
    lap = bangun_lapisan([_promo("p", "DISKON TETAP", "diskon", 174900),
                          _promo("p", "Flash Sale 28/10", "flash_sale", 109900)])["p"]
    n = nilai_produk(lap, {"s1": 300000.0}, [], NOW)
    assert n["harga_min"] == 109900 and n["menang"]["jenis"] == "flash"
    assert n["kepastian"] == "perkiraan"


def test_flash_belum_mulai_tidak_dihitung():
    lap = bangun_lapisan([_promo("p", "DISKON TETAP", "diskon", 174900),
                          _promo("p", "Flash Sale 29/10", "flash_sale", 109900, mulai_jam=20, akhir_jam=40)])["p"]
    assert nilai_produk(lap, {"s1": 300000.0}, [], NOW)["harga_min"] == 174900


def test_pesanan_cocok_dengan_voucher_terkonfirmasi():
    lap = bangun_lapisan([_promo("p", "Flash Sale 28/10", "flash_sale", 109900)])["p"]
    ps = [{"waktu": NOW - timedelta(hours=1), "sku_id": "s1", "harga": 103900.0}]
    n = nilai_produk(lap, {"s1": 300000.0}, ps, NOW)
    assert n["kepastian"] == "terkonfirmasi" and n["median_dibayar"] == 103900


def test_pesanan_jauh_lebih_murah_ditandai_tersembunyi():
    lap = bangun_lapisan([_promo("p", "DISKON TETAP", "diskon", 174900)])["p"]
    ps = [{"waktu": NOW - timedelta(hours=h), "sku_id": "s1", "harga": 120000.0} for h in (1, 2, 3)]
    assert nilai_produk(lap, {"s1": 300000.0}, ps, NOW)["kepastian"] == "ada_lapisan_tersembunyi"


def test_pesanan_dinilai_pada_jamnya_bukan_sekarang():
    # flash sudah berakhir sekarang, tapi pesanan 5 jam lalu dibayar harga flash
    lap = bangun_lapisan([_promo("p", "DISKON TETAP", "diskon", 174900),
                          _promo("p", "Flash lama", "flash_sale", 109900, mulai_jam=-8, akhir_jam=-1)])["p"]
    ps = [{"waktu": NOW - timedelta(hours=5), "sku_id": "s1", "harga": 109900.0}]
    n = nilai_produk(lap, {"s1": 300000.0}, ps, NOW)
    assert n["harga_min"] == 174900 and n["kepastian"] == "terkonfirmasi"


def test_harga_sku_dipakai_bila_ada():
    lap = bangun_lapisan([_promo("p", "SmartAuto_FixPrice_1", "diskon", 80000, sku="s1")])["p"]
    n = nilai_produk(lap, {"s1": 300000.0, "s2": 300000.0}, [], NOW)
    assert (n["harga_min"], n["harga_max"]) == (80000, 300000)


def test_klasifikasi():
    assert klasifikasi(100, 100) == "pas"
    assert klasifikasi(94, 100) == "pas_potongan"
    assert klasifikasi(70, 100) == "lebih_murah"
    assert klasifikasi(120, 100) == "lebih_mahal"
    assert klasifikasi(100, None) == "tanpa_acuan"


def test_catatan_smart_dan_tumpuk():
    lap = bangun_lapisan([_promo("p", "Beli Banyak 23/05 _smart", "campaign", 0),
                          _promo("p", "DISKON TETAP", "diskon", 1000),
                          _promo("p", "Flash Sale", "flash_sale", 900)])["p"]
    c = catatan(lap, NOW)
    assert any("tidak bisa masuk flash sale" in x for x in c)
    assert any("bersamaan" in x for x in c)


def test_program_yang_sudah_dimatikan_tetap_menjelaskan_pesanan_lama():
    # SmartAuto 130.900 sudah dimatikan; pesanan 3 jam lalu dibayar harga itu.
    lap = bangun_lapisan([_promo("p", "SmartAuto_FixPrice_1", "diskon", 130900, mulai_jam=-8, nonaktif=True)])["p"]
    ps = [{"waktu": NOW - timedelta(hours=3), "sku_id": "s1", "harga": 130900.0}]
    n = nilai_produk(lap, {"s1": 350000.0}, ps, NOW)
    assert n["harga_min"] == 350000
    assert n["kepastian"] == "terkonfirmasi"


def test_cocok_lapisan_lain_bukan_termurah():
    lap = bangun_lapisan([_promo("p", "DISKON TETAP", "diskon", 174900),
                          _promo("p", "Flash Sale", "flash_sale", 109900)])["p"]
    ps = [{"waktu": NOW - timedelta(hours=1), "sku_id": "s1", "harga": 174900.0} for _ in range(3)]
    n = nilai_produk(lap, {"s1": 300000.0}, ps, NOW)
    assert n["kepastian"] == "harga_belum_berlaku"
