from services.iklan_evaluasi import nilai_kampanye, roas_impas, susun_rencana


def test_roas_impas_dari_margin_kontribusi():
    # 200rb × (1 − 0,27) − 86rb = 60rb → impas 200/60
    assert round(roas_impas(200_000, 86_000, 0.27), 2) == 3.33
    assert roas_impas(100_000, 80_000, 0.27) is None
    assert roas_impas(100_000, None, 0.27) is None
    assert roas_impas(0, 50_000, 0.27) is None


def test_penilaian_kampanye():
    assert nilai_kampanye(10_000, 100_000, 1, 3.33)["penilaian"] == "belum_cukup_data"
    assert nilai_kampanye(100_000, 200_000, 1, 3.33)["penilaian"] == "rugi"
    assert nilai_kampanye(100_000, 350_000, 2, 3.33)["penilaian"] == "impas"
    untung = nilai_kampanye(100_000, 500_000, 3, 3.33)
    assert untung["penilaian"] == "untung" and untung["laba_setelah_iklan"] > 0
    assert nilai_kampanye(100_000, 500_000, 3, None)["penilaian"] == "tidak_layak"
    # belanja kecil tapi sudah menghabiskan margin satu unit tanpa pesanan
    assert nilai_kampanye(25_000, 0, 0, 3.33, margin_unit=20_000)["penilaian"] == "rugi"


def _k(cid, penilaian, berjalan=True, budget=20_000, stok=50, laba=0):
    return {"campaign_id": cid, "nama": f"k{cid}", "berjalan": berjalan, "budget": budget,
            "penilaian": penilaian, "alasan": penilaian, "stok": stok, "laba_setelah_iklan": laba}


def test_rencana_menjeda_rugi_dan_menjaga_budget():
    kampanye = [_k(1, "untung", laba=50_000), _k(2, "rugi"), _k(3, "untung", stok=2),
                _k(4, "untung", laba=10_000), _k(5, "rugi", berjalan=False)]
    kandidat = [
        {"item_id": 10, "nama": "A", "roas_impas": 3.0, "stok": 40, "unit_30hari": 5},
        {"item_id": 11, "nama": "B", "roas_impas": 8.0, "stok": 40, "unit_30hari": 9},
        {"item_id": 12, "nama": "C", "roas_impas": 3.0, "stok": 3, "unit_30hari": 9},
        {"item_id": 13, "nama": "D", "roas_impas": 2.5, "stok": 40, "unit_30hari": 1},
    ]
    r = susun_rencana(kampanye, kandidat, budget_harian=60_000)
    per = {(a.get("campaign_id") or a.get("item_id")): a["aksi"] for a in r["aksi"]}
    assert per[1] == "pertahankan" and per[4] == "pertahankan"
    assert per[2] == "jeda" and per[3] == "jeda"
    assert 5 not in per
    assert per[10] == "nyalakan" and 11 not in per and 12 not in per
    assert 13 not in per
    assert r["budget_terpakai"] <= 60_000


def test_pesan_telegram_simulasi_dan_saldo_nol():
    from services.iklan_otomatis import pesan
    rencana = {"budget_harian": 100_000, "aksi": [
        {"aksi": "pertahankan", "nama": "A", "alasan": "x"},
        {"aksi": "jeda", "nama": "B_*", "alasan": "ROAS 1.0 di bawah impas 3.3", "campaign_id": 2},
        {"aksi": "nyalakan", "nama": "C", "alasan": "stok 40"}]}
    teks = pesan("1", 0.0, rencana, [], False)
    assert "SIMULASI" in teks and "Saldo iklan Rp0" in teks
    assert "JEDA: B" in teks and "*" not in teks and "SARAN NYALAKAN: C" in teks
    assert pesan("1", 5.0, {"budget_harian": 1, "aksi": [rencana["aksi"][0]]}, [], False) is None
