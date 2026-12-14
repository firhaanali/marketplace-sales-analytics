from services.settlement_ratio import pilih_rasio


def test_bucket_terdekat_yang_cukup_data():
    rows = [{"aff": 0, "n": 30, "settle_pct": 80.0}, {"aff": 15, "n": 12, "settle_pct": 70.0}]
    assert pilih_rasio(rows, 15) == 0.70
    assert pilih_rasio(rows, 0) == 0.80


def test_toko_sepi_pakai_bucket_terendah_bila_gabungan_cukup():
    rows = [{"aff": 0, "n": 6, "settle_pct": 78.11}, {"aff": 10, "n": 8, "settle_pct": 72.75}]
    assert pilih_rasio(rows, 15) == 0.7275
    assert pilih_rasio([{"aff": 0, "n": 9, "settle_pct": 78.0}], 15) is None
    assert pilih_rasio([], 15) is None
