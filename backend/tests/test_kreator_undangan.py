from services.kreator_undangan import komisi_produk, saring_kreator, saring_terbukti


def _k(u, pengikut=50_000, gmv=2_000, punya_id=True):
    return {"username": u, "follower_count": pengikut, "gmv": gmv, "punya_id": punya_id}


def test_kreator_terlalu_besar_dan_sudah_diundang_dilewati():
    # GMV: batas = persentil 75 kumpulan sendiri → hanya yang jauh di atas dibuang
    r = saring_kreator([_k("a"), _k("besar", pengikut=900_000), _k("gmvtinggi", gmv=50_000),
                        _k("lama"), _k("tanpaid", punya_id=False), _k("b"), _k("c"), _k("d")],
                       {"lama"}, maks=2)
    assert [k["username"] for k in r["pilih"]] == ["a", "b"]
    assert r["dilewati"] == {"terlalu_besar": 2, "sudah_diundang": 1, "tanpa_id": 1}
    assert r["gmv_maks"] == 2_000


def test_komisi_tidak_memakan_margin_minimum():
    # Owner's scheme: invites start at 10% even when margin could afford more (15% is earned later)
    assert komisi_produk(200_000, 90_000, 0.18, 8) == 10.0
    # open collaboration already 12% -> invite matches it (lower would attract nobody)
    assert komisi_produk(200_000, 90_000, 0.18, 12) == 12.0
    assert komisi_produk(200_000, 90_000, 0.18, 18) == 15.0
    # 100rb × 0,82 − 60rb = 22% → ruang 12% ≥ 10%
    assert komisi_produk(100_000, 60_000, 0.18, 8) == 10.0
    # ruang 12% < komisi terbuka 13% → tidak layak
    assert komisi_produk(100_000, 60_000, 0.18, 13) is None
    assert komisi_produk(100_000, 70_000, 0.18, 8) is None
    assert komisi_produk(None, 70_000, 0.18, 8) is None


def test_isi_undangan_hanya_kreator_ber_id_dan_produk_layak():
    from services.kreator_undangan import isi_undangan
    rencana = {
        "kreator": [{"username": "a"}, {"username": "tanpa"}, {"username": "b"}],
        "_open_id": {"a": "OA", "b": "OB"},
        "produk": [{"product_id": "1", "layak": True, "stok": 5, "komisi_undangan_pct": 15.0},
                   {"product_id": "2", "layak": False, "stok": 99, "komisi_undangan_pct": None},
                   {"product_id": "3", "layak": True, "stok": 50, "komisi_undangan_pct": 12.0}],
    }
    b = isi_undangan(rencana, 1, 1_000)
    assert b["creator_user_open_ids"] == ["OA"] and b["_kreator"] == ["a"]
    assert [p["id"] for p in b["products"]] == ["3", "1"]
    assert b["products"][0]["target_commission_rate"] == 1200
    assert b["end_time"] == str(1_000 + 30 * 86400)
    assert isi_undangan({**rencana, "_open_id": {}}, 5, 0) is None


def test_kontak_penjual_format_wa_dan_kosong():
    from services.kreator_undangan import kontak_penjual
    assert kontak_penjual("", "") is None
    k = kontak_penjual(" a@b.co ", "0812-3456")
    assert k == {"email": "a@b.co", "phone": {"country_code": "+62", "number": "8123456"}}


def test_kreator_terbukti_diurutkan_dan_disaring():
    t = [{"username": "Kreator_satu", "qty": 1400}, {"username": "sudah", "qty": 50},
         {"username": "target", "qty": 40, "kolaborasi_target": True},
         {"username": "sekali", "qty": 1}, {"username": "tautan", "qty": 9, "jenis": {"LINKSHARE": 8, "VIDEO": 1}},
         {"username": "tanpaid", "qty": 9}]
    r = saring_terbukti(t, {"sudah"}, {"kreator_satu": "x", "sekali": "y", "tautan": "z"})
    assert [k["username"] for k in r["pilih"]] == ["Kreator_satu"]
    assert r["dilewati"] == {"sudah_diundang": 2, "tanpa_id": 1, "kurang_bukti": 2}
