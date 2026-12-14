from services.rincian_biaya import LAIN, bagi, dari_lazada, dari_shopee, dari_tiktok, susun_ringkasan


def test_dari_tiktok_pesanan_aster_tutup_ke_uang_cair():
    # Angka nyata pesanan 500000000000000006 (dibulatkan): pendapatan 109.900 → cair 66.942
    txn = {
        "revenue_amount": "109900", "settlement_amount": "66942",
        "shipping_cost_amount": "-990",
        "shipping_cost_breakdown": {"logistics_service_fee": "-990"},
        "fee_tax_breakdown": {
            "fee": {"affiliate_commission_amount": "-15880", "affiliate_commission_amount_before_pit": "-15880",
                    "dynamic_commission_amount": "-8792", "platform_commission_amount": "-7803",
                    "bonus_cashback_service_fee_amount": "-4396", "pre_order_service_fee_amount": "-3297",
                    "vn_fix_infrastructure_fee": "-1250", "sfp_service_fee_amount": "0"},
            "tax": {"article_22_income_tax_withheld": "-550"},
        },
    }
    r = dari_tiktok(txn)
    assert r["pendapatan"] == 109900
    assert "affiliate_commission_amount_before_pit" not in r["biaya"]
    assert "sfp_service_fee_amount" not in r["biaya"]
    assert r["biaya"]["logistics_service_fee"] == -990
    assert "ongkir_seller" not in r["biaya"] and LAIN not in r["biaya"]
    assert round(r["pendapatan"] + sum(r["biaya"].values())) == 66942


def test_dari_tiktok_selisih_masuk_lain():
    r = dari_tiktok({"revenue_amount": "100000", "settlement_amount": "80000",
                     "fee_tax_breakdown": {"fee": {"platform_commission_amount": "-15000"}}})
    assert r["biaya"][LAIN] == -5000


def test_dari_shopee_fee_positif_jadi_potongan():
    r = dari_shopee({"commission_fee": 8000, "service_fee": "4000", "seller_order_processing_fee": 1250,
                     "ams_commission_fee": 3000}, pendapatan=100000, cair=83750)
    assert r["biaya"]["commission_fee"] == -8000
    assert r["biaya"]["order_ams_commission_fee"] == -3000
    assert LAIN not in r["biaya"]


def test_dari_lazada_kelompok_dan_pembalikan():
    r = dari_lazada([
        {"fee_name": "Item Price Credit", "amount": "100,000.00"},
        {"fee_name": "Commission", "amount": "-6000"},
        {"fee_name": "Reversal Commission", "amount": "1000"},
        {"fee_name": "Payment Fee", "amount": "-1800"},
        {"fee_name": "Promotional Charges Vouchers", "amount": "-5000"},
    ])
    assert r["pendapatan"] == 100000
    assert r["biaya"] == {"commission": -5000, "payment fee": -1800, "promotional charges vouchers": -5000}


def test_bagi_per_item():
    assert bagi({"pendapatan": 200, "biaya": {"a": -20}}, 0.25) == {"pendapatan": 50, "biaya": {"a": -5}}
    assert bagi(None, 0.5) is None


def test_ringkasan_persen_porsi_dan_biaya_tetap():
    baris = [
        (100000, 1, {"platform_commission_amount": -7000, "vn_fix_infrastructure_fee": -1250,
                     "affiliate_commission_amount": -15000}),
        (200000, 1, {"platform_commission_amount": -14000, "vn_fix_infrastructure_fee": -1250}),
        (150000, 1, {"platform_commission_amount": -10500, "vn_fix_infrastructure_fee": -1250}),
        (120000, 1, {"platform_commission_amount": -8400, "vn_fix_infrastructure_fee": -1250}),
    ]
    b = {x["kode"]: x for x in susun_ringkasan("tiktok", baris)["biaya"]}
    assert b["platform_commission_amount"]["jenis"] == "persen"
    assert b["platform_commission_amount"]["persen"] == 7.0
    assert b["platform_commission_amount"]["porsi"] == 1.0
    assert b["vn_fix_infrastructure_fee"]["jenis"] == "tetap"
    assert b["vn_fix_infrastructure_fee"]["rp"] == 1250
    aff = b["affiliate_commission_amount"]
    assert aff["afiliasi"] and aff["persen"] == 15.0 and aff["porsi"] == 0.25
