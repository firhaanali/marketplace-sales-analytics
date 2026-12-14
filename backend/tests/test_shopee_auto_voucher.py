from services.shopee_promo import pilih_saran_toko, voucher_toko_umum


def test_hadiah_ikuti_toko_tidak_dihitung_voucher_toko():
    vl = [
        {"voucher_id": 1, "voucher_name": "Voucher Ikuti Toko", "voucher_type": 1, "voucher_purpose": 3},
        {"voucher_id": 2, "voucher_name": "Hadiah Follow", "voucher_type": 1},
        {"voucher_id": 3, "voucher_name": "Voucher Produk", "voucher_type": 2, "voucher_purpose": 0},
    ]
    fp = [{"campaign_id": 9, "follow_prize_name": "hadiah follow"}]
    assert voucher_toko_umum(vl, fp) == []


def test_voucher_toko_biasa_dihitung():
    vl = [{"voucher_id": 4, "voucher_name": "Hemat Belanja", "voucher_type": 1, "voucher_purpose": 0}]
    assert voucher_toko_umum(vl, []) == vl


def test_pilih_saran_paling_aman_untuk_semua_produk():
    saran = [
        {"tier_label": "Premium", "nominal": 8000, "min_belanja": 350000},
        {"tier_label": "Menengah", "nominal": 7500, "min_belanja": 240000},
    ]
    assert pilih_saran_toko(saran)["tier_label"] == "Premium"
    assert pilih_saran_toko([]) is None
