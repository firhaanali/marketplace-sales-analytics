import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.parsers.shopee_parser import ShopeeParser, _shopee_price  # noqa: E402


def _order(**over) -> dict:
    row = {
        "No. Pesanan": "2606010001AAAA",
        "Status Pesanan": "Selesai",
        "Nomor Referensi SKU": "Ixora-Brown-All Size",
        "SKU Induk": "Ixora",
        "Nama Produk": "Ixora Gamis",
        "Nama Variasi": "Brown",
        "Jumlah": "1",
        "Dibayar Pembeli": "179.900",
        "Total Pembayaran": "189.900",
        "Waktu Pembayaran Dilakukan": "2026-06-01 10:00",
        "Waktu Pesanan Dibuat": "2026-06-01 09:50",
    }
    row.update(over)
    return row


def _orders_xlsx(tmp_path, rows) -> Path:
    p = tmp_path / "Order.all.xlsx"
    pd.DataFrame(rows).to_excel(p, index=False)
    return p


def _inc(**over) -> dict:
    row = {
        "No. Pesanan": "2606010001AAAA",
        "Harga Asli Produk": 200000,
        "Total Diskon Produk": 0,
        "Diskon Produk dari Shopee": 5000,
        "Total Penghasilan": 140000,
        "Jumlah Pengembalian Dana ke Pembeli": 0,
        "Biaya Administrasi": -10000,
        "Biaya Layanan": -8000,
        "Biaya Proses Pesanan": -1250,
        "Biaya Transaksi": -3000,
        "Biaya Program Hemat Biaya Kirim": -2000,
        "Biaya Kampanye": -500,
        "Biaya Komisi AMS": -6000,
        "Premi": -250,
        "Tanggal Dana Dilepaskan": "2026-06-08",
    }
    row.update(over)
    return row


def _income_xlsx(tmp_path, rows, summary=True) -> Path:
    p = tmp_path / "Income.xlsx"
    df = pd.DataFrame(rows)
    if summary:
        df = pd.concat([df, pd.DataFrame([{"Total Penghasilan": 999999}])], ignore_index=True)
    with pd.ExcelWriter(p) as w:
        # 5 baris judul/filler di atas, header tepat di index 5
        pd.DataFrame([["Laporan Penghasilan"], [""], [""], [""], [""]]).to_excel(
            w, sheet_name="Income", index=False, header=False, startrow=0)
        df.to_excel(w, sheet_name="Income", index=False, startrow=5)
    return p


@pytest.mark.parametrize("raw,expected", [
    ("179.900", 179900.0),
    ("1.250.000", 1250000.0),
    ("0", 0.0),
    ("", 0.0),
    ("179.900,50", 179900.5),
])
def test_shopee_price_format_indonesia(raw, expected):
    assert _shopee_price(raw) == expected


def test_orders_harga_179_900_jadi_179900(tmp_path):
    p = _orders_xlsx(tmp_path, [_order()])
    df = ShopeeParser().parse_orders(p).df
    r = df.iloc[0]
    assert r["net_sales"] == 179900.0
    assert r["order_amount"] == 189900.0
    assert r["quantity"] == 1
    assert r["order_status"] == "selesai"
    assert r["bulan"] == "2026-06"
    assert r["marketplace"] == "shopee"
    assert r["handling_fee"] == 0.0


def test_orders_harga_berdesimal_titik(tmp_path):
    p = _orders_xlsx(tmp_path, [_order(**{"Dibayar Pembeli": "179900.5"})])
    r = ShopeeParser().parse_orders(p).df.iloc[0]
    assert r["net_sales"] == 179900.5


def test_orders_sku_fallback_sku_induk_lalu_unknown(tmp_path):
    p = _orders_xlsx(tmp_path, [
        _order(**{"No. Pesanan": "A1", "Nomor Referensi SKU": ""}),
        _order(**{"No. Pesanan": "A2", "Nomor Referensi SKU": "", "SKU Induk": ""}),
    ])
    df = ShopeeParser().parse_orders(p).df.set_index("order_id")
    assert df.loc["A1", "seller_sku"] == "Ixora"
    assert df.loc["A2", "seller_sku"] == "UNKNOWN__A2"


def test_orders_kunci_ganda_diberi_akhiran(tmp_path):
    p = _orders_xlsx(tmp_path, [_order(), _order()])
    keys = ShopeeParser().parse_orders(p).df["order_item_key"].tolist()
    assert len(set(keys)) == 2


def test_validate_order_file(tmp_path):
    assert ShopeeParser().validate_order_file(_orders_xlsx(tmp_path, [_order()])) == []
    bad = tmp_path / "bad.xlsx"
    pd.DataFrame([{"No. Pesanan": "1"}]).to_excel(bad, index=False)
    errs = ShopeeParser().validate_order_file(bad)
    assert errs and "Kolom tidak ditemukan" in errs[0]


def test_income_baris_ringkasan_dibuang_dan_validasi(tmp_path):
    p = _income_xlsx(tmp_path, [_inc()])
    assert ShopeeParser().validate_income_file(p) == []
    df = ShopeeParser().parse_income(p).df
    assert df["order_id"].tolist() == ["2606010001AAAA"]


def test_income_biaya_platform_vs_ams(tmp_path):
    p = _income_xlsx(tmp_path, [_inc()])
    r = ShopeeParser().parse_income(p).df.iloc[0]
    # platform = semua FEE_COLS kecuali AMS (negatif)
    assert r["platform_commission"] == -(10000 + 8000 + 1250 + 3000 + 2000 + 500 + 250)
    # AMS dipisah sebagai komisi affiliate
    assert r["affiliate_commission"] == -6000.0
    assert r["total_fees"] == r["platform_commission"] + r["affiliate_commission"]
    assert r["platform_discounts"] == 5000.0
    assert r["settlement_amount"] == 140000.0
    assert r["settled_time"] == pd.Timestamp("2026-06-08")


def test_income_tanpa_kolom_ams_nol(tmp_path):
    row = _inc()
    row.pop("Biaya Komisi AMS")
    p = _income_xlsx(tmp_path, [row])
    r = ShopeeParser().parse_income(p).df.iloc[0]
    assert r["affiliate_commission"] == 0.0


def test_returns_full_return(tmp_path):
    p = _income_xlsx(tmp_path, [
        _inc(),
        _inc(**{"No. Pesanan": "RET1", "Total Penghasilan": -25000,
                "Jumlah Pengembalian Dana ke Pembeli": 180000}),
    ])
    res = ShopeeParser().parse_returns(p)
    assert len(res) == 1
    r = res[0]
    assert r.order_id == "RET1" and r.tipe_retur == "full_return"
    assert r.bulan == "2026-06"
    assert r.kerugian_total == 25000.0
    assert r.settlement_retur == -25000.0
    assert r.kerugian_komisi == 31000.0   # |-(10000+8000+1250+3000+2000+500+6000+250)|


def test_returns_partial_return(tmp_path):
    p = _income_xlsx(tmp_path, [
        _inc(**{"No. Pesanan": "PART1", "Total Penghasilan": 0,
                "Jumlah Pengembalian Dana ke Pembeli": 40000}),
    ])
    res = ShopeeParser().parse_returns(p)
    assert len(res) == 1
    assert res[0].tipe_retur == "partial_return"
    assert res[0].kerugian_total == 40000.0
    assert res[0].kerugian_komisi == 0.0


def test_returns_tanpa_retur(tmp_path):
    assert ShopeeParser().parse_returns(_income_xlsx(tmp_path, [_inc()])) == []
