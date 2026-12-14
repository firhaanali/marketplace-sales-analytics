from services.lazada_promotion_sync import peta_flexi, peta_voucher


def test_peta_voucher_nominal_dan_persen():
    r = {"id": 9, "voucher_name": "Voucher Toko Nov", "voucher_discount_type": "MONEY_VALUE_OFF",
         "offering_money_value_off": "5000", "criteria_over_money": "150000", "issued": 100, "limit": 1,
         "period_start_time": 1763000000000, "period_end_time": "1765000000000", "status": "ONGOING"}
    p = peta_voucher(r, "COLLECTIBLE_VOUCHER")
    assert p["external_id"] == "voucher-9" and p["diskon_nominal"] == 5000 and p["diskon_pct"] is None
    assert p["min_belanja"] == 150000 and p["kuota_penggunaan"] == 100 and p["batas_klaim_per_user"] == 1
    assert p["mulai_at"].year == 2025 and p["berakhir_at"] > p["mulai_at"]
    q = peta_voucher({**r, "voucher_discount_type": "PERCENTAGE_DISCOUNT_OFF",
                      "offering_percentage_discount_off": 5}, "CODE_VOUCHER")
    assert q["diskon_pct"] == 5 and q["diskon_nominal"] is None


def test_peta_voucher_tanpa_waktu_dilewati_dan_pengikut_ditandai():
    assert peta_voucher({"id": 1, "voucher_name": "x"}, "COLLECTIBLE_VOUCHER") is None
    p = peta_voucher({"id": 2, "voucher_name": "Hadiah", "display_area": "STORE_FOLLOWER",
                      "period_start_time": "2026-11-01 00:00:00", "period_end_time": "2026-12-01 00:00:00"},
                     "COLLECTIBLE_VOUCHER")
    assert p["nama"] == "Hadiah (Pengikut)"


def test_peta_flexi_aktif_dan_selesai():
    r = {"id": 5, "name": "Beli 2", "start_time": 1763000000000, "end_time": 1765000000000, "status": "ONGOING",
         "discount_type": "discount", "discount_value": ["5", "6", "7"], "order_numbers": 10}
    p = peta_flexi(r)
    assert p["nama"] == "Beli 2 (Flexi Combo)" and p["diskon_pct"] == 5 and p["kuota_penggunaan"] == 10
    assert peta_flexi({**r, "status": "FINISH"}) is None


def test_alat_lazada_dikenali_dari_nama():
    from services.voucher_rekomendasi import alat_voucher
    assert alat_voucher("lazada", "Hadiah (Pengikut)") == "pengikut"
    assert alat_voucher("lazada", "Beli 2 (Flexi Combo)") == "flexi"
    assert alat_voucher("lazada", "Voucher Toko Nov") == "toko"
