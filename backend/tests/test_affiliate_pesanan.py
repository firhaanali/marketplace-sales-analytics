from services.tiktok_affiliate_pesanan import ringkas


def test_ringkas_per_kreator_urut_omzet():
    orders = [
        {"id": "1", "create_time": 100, "skus": [
            {"creator_username": "a", "quantity": 2, "price": {"amount": "100000"}, "content_type": "LIVE",
             "seller_sku": "Aster-Beige", "estimated_paid_commission": {"amount": "25000"}}]},
        {"id": "2", "create_time": 200, "skus": [
            {"creator_username": "b", "quantity": 1, "price": "50000", "content_type": "VIDEO",
             "seller_sku": "Freesia-Merah", "fully_return": True}]},
        {"id": "3", "create_time": 300, "skus": [{"creator_username": None, "quantity": 1}]},
    ]
    h = ringkas(orders)
    assert [k["username"] for k in h] == ["a", "b"]
    assert h[0]["omzet"] == 200000 and h[0]["komisi"] == 25000 and h[0]["jenis"] == {"LIVE": 2}
    assert h[0]["produk"] == {"Aster": 2}
    assert h[1]["retur"] == 1 and h[1]["pesanan"] == 1


def test_kolaborasi_target_ditandai():
    from services.tiktok_affiliate_pesanan import ringkas
    r = ringkas([{"id": "1", "create_time": 1, "skus": [{"creator_username": "a", "quantity": 1,
                                                         "target_collaboration_id": "77"}]},
                 {"id": "2", "create_time": 1, "skus": [{"creator_username": "b", "quantity": 1,
                                                         "target_collaboration_id": ""}]}])
    assert {k["username"]: k["kolaborasi_target"] for k in r} == {"a": True, "b": False}


def test_ringkas_laba_hanya_baris_cair():
    from services.tiktok_affiliate_pesanan import kreator_per_baris, ringkas_laba
    peta = kreator_per_baris([
        {"id": "1", "skus": [{"creator_username": "a", "seller_sku": "LAT-BEI"}]},
        {"id": "2", "skus": [{"creator_username": "a", "seller_sku": "X"}, {"creator_username": "b", "seller_sku": "Y"}]},
        {"id": "3", "skus": [{"creator_username": "b", "seller_sku": "Z"}]},
    ])
    baris = [
        {"order_id": "1", "seller_sku": "lat-bei", "quantity": 2, "net_sales": 200000, "affiliate_commission": -20000,
         "laba_bersih": 40000, "hpp_tersedia": True, "order_status": "selesai"},
        {"order_id": "2", "seller_sku": "Y", "quantity": 1, "net_sales": 100000, "affiliate_commission": -10000,
         "laba_bersih": 5000, "hpp_tersedia": False, "order_status": "selesai"},
        {"order_id": "2", "seller_sku": "tak-dikenal", "quantity": 1, "laba_bersih": 9, "order_status": "selesai"},
        {"order_id": "3", "seller_sku": "Z-alias", "quantity": 3, "laba_bersih": None, "order_status": "dikirim"},
        {"order_id": "3", "seller_sku": "Z-alias", "quantity": 1, "laba_bersih": None, "order_status": "dibatalkan"},
        {"order_id": "9", "seller_sku": "Q", "quantity": 1, "laba_bersih": 1, "order_status": "selesai"},
    ]
    h = ringkas_laba(baris, peta)
    assert h["a"] == {"pcs_cair": 2, "omzet_cair": 200000, "komisi_cair": 20000, "laba_seller": 40000,
                      "tanpa_hpp": 0, "pcs_belum_cair": 0}
    assert h["b"]["pcs_cair"] == 1 and h["b"]["laba_seller"] == 5000 and h["b"]["tanpa_hpp"] == 1
    assert h["b"]["pcs_belum_cair"] == 3


def test_susun_pesanan_kreator_hanya_milik_kreator():
    from datetime import datetime, timezone
    from services.tiktok_affiliate_pesanan import kreator_per_baris, susun_pesanan_kreator
    peta = kreator_per_baris([{"id": "1", "skus": [{"creator_username": "Oleander", "seller_sku": "Gerbera-Black-L"}]},
                              {"id": "2", "skus": [{"creator_username": "lain", "seller_sku": "X"}]}])
    t = datetime(2026, 10, 20, tzinfo=timezone.utc)
    baris = [
        {"order_id": "1", "seller_sku": "Gerbera-Black-L", "quantity": 1, "net_sales": 19185, "affiliate_commission": -2878,
         "laba_kotor": 10708, "hpp_total": 40000, "laba_bersih": -29292, "hpp_tersedia": True, "paid_time": t,
         "order_status": "selesai"},
        {"order_id": "2", "seller_sku": "X", "quantity": 1, "net_sales": 1, "laba_bersih": 1, "paid_time": t},
    ]
    r = susun_pesanan_kreator(baris, peta, "oleander", {"1": "LIVE"})
    assert len(r) == 1
    assert r[0]["laba"] == -29292 and r[0]["komisi"] == 2878 and r[0]["komisi_pct"] == 15.0
    assert r[0]["jenis"] == "LIVE" and r[0]["cair"] == 10708 and r[0]["tanpa_hpp"] is False
