from api.rincian_uang import angka_datar


def test_angka_datar_menjumlah_fee_dan_melewati_id_waktu():
    data = {"statement_transactions": [
        {"id": "123", "order_create_time": 1700000000, "settlement_amount": "100000",
         "fee_tax_breakdown": {"fee": {"pre_order_service_fee_amount": "-3000", "currency": "IDR"}}},
        {"id": "124", "settlement_amount": "50000",
         "fee_tax_breakdown": {"fee": {"pre_order_service_fee_amount": "-1500"}}},
    ]}
    d = angka_datar(data)
    assert d["statement_transactions.settlement_amount"] == 150000
    assert d["statement_transactions.fee_tax_breakdown.fee.pre_order_service_fee_amount"] == -4500
    assert not any("time" in k or k.endswith(".id") for k in d)
