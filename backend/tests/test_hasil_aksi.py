from services.hasil_aksi import nilai, nilai_undangan, perubahan_harga, produk_dari_sku, teks_mingguan


def test_perubahan_harga_semua_bentuk_audit():
    shopee = {"items": [{"seller_sku": "Freesia-Merah-M", "old_price": 120000, "new_price": 129900}]}
    usulan = {"models": [{"seller_sku": "Jasmin-Biru", "dari": 80000, "ke": 89900}]}
    tiktok = {"skus": [{"seller_sku": "Aster-Hitam", "current_price": 174900, "new_price": 169900}]}
    assert perubahan_harga(shopee) == [{"seller_sku": "Freesia-Merah-M", "dari": 120000.0, "ke": 129900.0}]
    assert perubahan_harga(usulan)[0]["ke"] == 89900.0
    assert perubahan_harga(tiktok)[0]["dari"] == 174900.0
    assert perubahan_harga(None) == [] and perubahan_harga({"items": [{"old_price": 1}]}) == []
    assert produk_dari_sku("Aster-Hitam-XL") == "aster"


def test_nilai_dikoreksi_tren_toko():
    # product doubled but whole store doubled too -> not credited to the action
    assert nilai(10, 20, 100, 200, 14, 14)["verdict"] == "datar"
    assert nilai(10, 20, 100, 100, 14, 14) == {"verdict": "naik", "lift": 2.0}
    assert nilai(20, 5, 100, 100, 14, 14)["verdict"] == "turun"
    assert nilai(10, 20, 100, 100, 14, 3)["verdict"] == "menunggu"
    assert nilai(0, 0, 100, 100, 14, 14)["verdict"] == "tidak_laku"
    assert nilai(1, 1, 100, 100, 14, 14)["verdict"] == "data_sedikit"
    # per-day rates: 7 days after with 10 pcs = same pace as 20 pcs in 14 days
    assert nilai(20, 10, 100, 50, 14, 7)["verdict"] == "datar"


def test_nilai_undangan():
    assert nilai_undangan(3, 2) == "menjual"
    assert nilai_undangan(0, 5) == "menunggu"
    assert nilai_undangan(0, 20) == "belum_menjual"


def test_teks_mingguan_hanya_bila_ada_hasil():
    assert teks_mingguan({"aksi": [{"jenis": "harga", "verdict": "datar"}]}) is None
    t = teks_mingguan({"aksi": [
        {"jenis": "harga", "verdict": "naik", "produk": "freesia", "marketplace": "shopee", "arah": "turun",
         "sebelum": {"pcs": 2}, "sesudah": {"pcs": 9}},
        {"jenis": "undangan", "verdict": "menjual", "kreator": "queensrahelia", "sesudah": {"pcs": 3}},
        {"jenis": "undangan", "verdict": "belum_menjual", "kreator": "x", "sesudah": {"pcs": 0}}]})
    assert "Freesia shopee" in t and "1 dari 2 sudah menjual" in t and "queensrahelia 3 pcs" in t


def test_harga_lazada_memakai_harga_spesial():
    lz = {"items": [{"seller_sku": "Iris-Black", "old_price": 350000, "new_price": None, "new_sale_price": 199900}]}
    assert perubahan_harga(lz)[0]["ke"] == 199900.0


def test_promo_selesai_singkat_tetap_dinilai():
    # a 3-day promo that has ended is judged (min_hari=0), a running one waits a week
    assert nilai(3, 9, 100, 100, 3, 3, 0)["verdict"] == "naik"
    assert nilai(3, 9, 100, 100, 3, 3)["verdict"] == "menunggu"


def test_teks_mingguan_promo():
    t = teks_mingguan({"aksi": [{"jenis": "promo", "tipe": "bundle", "verdict": "turun", "produk": "camelia, dahlia",
                                 "marketplace": "shopee", "sebelum": {"pcs": 8}, "sesudah": {"pcs": 1}}]})
    assert "bundle" in t and "8 -> 1 pcs" in t
