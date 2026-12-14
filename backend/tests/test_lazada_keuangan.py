"""Angka dari probe-keuangan nyata 2026-11-08 (2 pesanan, 20 baris)."""
from services.lazada_keuangan import ringkas, terapkan

D, DI = "2000000000000011", "2000000000000012"
R, RI = "2000000000000010", "2000000000000013"


def _t(o, i, nama, jumlah, tgl="19 May 2026"):
    return {"order_no": o, "orderItem_no": i, "fee_name": nama, "amount": f"{jumlah:,.2f}",
            "paid_status": "paid", "transaction_date": tgl}


TRANSAKSI = [
    _t(D, DI, "Item Price Credit", 199900), _t(D, DI, "Commission", -12854), _t(D, DI, "Payment Fee", -3585),
    _t(D, DI, "Order Processing Fee", -1250), _t(D, DI, "Free Shipping Max Fee", -15596),
    _t(D, DI, "LazCoins Discount Promotion Fee", -11094),
    _t(D, DI, "Commission fee refund - correction for overcharge", 1649, "19 Aug 2026"),
    _t(R, RI, "Item Price Credit", 199900), _t(R, RI, "Commission", -12468), _t(R, RI, "Payment Fee", -3584),
    _t(R, RI, "Order Processing Fee", -1250), _t(R, RI, "Free Shipping Max Fee", -15595),
    _t(R, RI, "LazCoins Discount Promotion Fee", -11094), _t(R, RI, "Promotional Charges Vouchers", -6000),
    _t(R, RI, "Reversal Item Price", -199900), _t(R, RI, "Reversal of LazCoins Discount Promotion Fee", 11094),
    _t(R, RI, "Reversal Promotional Charges Vouchers", 6000), _t(R, RI, "Reversal Order Processing Fee", 1250),
    _t(R, RI, "Reversal Commission", 12468), _t(R, RI, "Customer Return Delivery Fee", -25000),
]


def test_ringkas_cocok_dengan_total_probe():
    k = ringkas(TRANSAKSI)
    assert len(TRANSAKSI) == 20
    d = k[f"{D}_{DI}"]
    assert d["settlement"] == 157170 and d["harga"] == 199900 and not d["retur"] and d["dibayar"]
    assert d["platform"] == -12854 - 3585 - 1250 - 15596 - 11094 + 1649
    assert d["tanggal"].month == 8
    r = k[f"{R}_{RI}"]
    assert r["retur"] and r["settlement"] == -44179


def test_terapkan_lunas_dan_retur():
    baris = [
        {"order_item_key": f"{D}_{DI}", "settlement_status": "belum_turun", "net_sales": 193900, "platform_discounts": 0},
        {"order_item_key": f"{R}_{RI}", "settlement_status": "dibatalkan", "net_sales": 193900, "platform_discounts": 0},
    ]
    lunas, retur = terapkan(baris, ringkas(TRANSAKSI))
    assert lunas == 1
    d = baris[0]
    assert d["settlement_status"] == "lunas" and d["settlement_amount"] == 157170
    # rakitan net_sales + diskon platform + total_fees = settlement (seperti Shopee)
    assert d["net_sales"] + d["platform_discounts"] + d["total_fees"] == d["settlement_amount"]
    assert baris[1]["settlement_status"] == "dibatalkan"
    assert len(retur) == 1 and retur[0]["kerugian_total"] == 44179
    assert retur[0]["fees_tetap"] == -44179


def test_belum_dibayar_tidak_dilunasi():
    belum = [dict(t, paid_status="not paid") for t in TRANSAKSI[:7]]
    baris = [{"order_item_key": f"{D}_{DI}", "settlement_status": "belum_turun", "net_sales": 1}]
    assert terapkan(baris, ringkas(belum)) == (0, [])
    assert baris[0]["settlement_status"] == "belum_turun"
