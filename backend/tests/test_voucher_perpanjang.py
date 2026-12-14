"""Renewing a store voucher as an exact copy that starts when the old one ends (14 Dec 2026)."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from services import voucher_perpanjang as vp
from tests.test_teks_peringatan import _POLA_BURUK

SEKARANG = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)
AKHIR = datetime(2026, 12, 16, 14, 32, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize("lama,baru", [("TKCOPREM3", "PREM4"), ("TKCOLIVE2", "LIVE3"), ("TKCOHEMAT", "HEMA2"),
                                       ("TKCOPR9", "PR10"), (None, "V2")])
def test_shopee_code(lama, baru):
    assert vp.kode_berikut(lama) == baru


@pytest.mark.parametrize("lama,baru", [
    ("Voucher Toko Des 2026", "Voucher Toko Jan 2027"),
    ("Pembeli berulang Rp4.000 Menengah 14 Des 2026", "Pembeli berulang Rp4.000 Menengah 13 Jan 2027"),
    ("Voucher pelanggan baru 15/11/2026, 19.34.39", "Voucher pelanggan baru 13 Jan 2027"),
    ("Hemat Belanja", "Hemat Belanja 13 Jan 2027"),
])
def test_names(lama, baru):
    assert vp.nama_berikut(lama, datetime(2027, 1, 13, 1, 0, tzinfo=timezone.utc)) == baru


def test_same_month_name_gets_the_date_instead():
    assert vp.nama_berikut("Voucher Toko Des 2026", AKHIR) == "Voucher Toko 16 Des 2026"


def test_schedule_starts_when_old_ends():
    mulai, selesai = vp.jadwal(AKHIR, 30, SEKARANG)
    assert mulai == AKHIR + timedelta(minutes=1) and selesai == mulai + timedelta(days=30)
    mulai, _ = vp.jadwal(SEKARANG - timedelta(hours=1), 30, SEKARANG)        # already ended: start shortly
    assert mulai == SEKARANG + timedelta(minutes=30)
    assert vp.jadwal(AKHIR, 400, SEKARANG)[1] - vp.jadwal(AKHIR, 400, SEKARANG)[0] == timedelta(days=90)


def test_shopee_copy():
    lama = {"voucher_name": "Voucher Produk PREM", "voucher_code": "TKCOPREM3", "voucher_type": 2, "reward_type": 2,
            "usage_quantity": 100, "min_basket_price": 265000, "display_channel_list": [1], "percentage": 3,
            "max_price": 8000, "item_id_list": [1, 2], "start_time": 1797257494, "end_time": 1799849494}
    p, r = vp.salin_shopee(lama, SEKARANG)
    assert p["voucher_code"] == "PREM4" and p["start_time"] == 1799849494 + 60
    assert p["end_time"] - p["start_time"] == 30 * 86400
    assert {k: p[k] for k in ("percentage", "max_price", "min_basket_price", "usage_quantity", "item_id_list")} == \
        {"percentage": 3, "max_price": 8000, "min_basket_price": 265000, "usage_quantity": 100, "item_id_list": [1, 2]}
    assert r["potongan"] == "3%, maks Rp8.000" and r["produk"] == 2


def _ms(t):
    return int(t.timestamp() * 1000)


def test_lazada_voucher_copy_and_refusals():
    lama = {"voucher_name": "Voucher Pengikut Des 2026", "display_area": "STORE_FOLLOWER", "apply": "ENTIRE_SHOP",
            "voucher_discount_type": "MONEY_VALUE_OFF", "offering_money_value_off": "10500",
            "criteria_over_money": "180000", "issued": 10, "limit": 1,
            "period_start_time": _ms(AKHIR - timedelta(days=30)), "period_end_time": _ms(AKHIR)}
    p, r = vp.salin_lazada_voucher(lama, SEKARANG)
    assert p["display_area"] == "STORE_FOLLOWER" and p["offering_money_value_off"] == "10500"
    assert p["issued"] == "10" and p["limit"] == "1" and p["voucher_name"] == "Voucher Pengikut 16 Des 2026"
    assert int(p["period_start_time"]) == _ms(AKHIR + timedelta(minutes=1)) == int(p["collect_start"])
    with pytest.raises(vp.TidakBisaDiperpanjang):
        vp.salin_lazada_voucher({**lama, "display_area": "STORE_NEW_BUYER_ONLY"}, SEKARANG)
    with pytest.raises(vp.TidakBisaDiperpanjang):
        vp.salin_lazada_voucher({**lama, "voucher_discount_type": "PERCENTAGE_DISCOUNT_OFF"}, SEKARANG)


def test_lazada_flexi_copy():
    lama = {"name": "Flexi Combo Des 2026", "criteria_type": "QUANTITY", "criteria_value": ["2", "3"],
            "discount_type": "discount", "discount_value": ["3", "4"], "order_numbers": 10, "stackable": False,
            "apply": "ENTIRE_SHOP", "start_time": _ms(AKHIR - timedelta(days=30)), "end_time": _ms(AKHIR)}
    p, r = vp.salin_lazada_flexi(lama, SEKARANG)
    assert p["apply"] == "ENTIRE_STORE" and json.loads(p["criteria_value"]) == ["2", "3"]
    assert json.loads(p["discount_value"]) == ["3", "4"] and p["order_numbers"] == "10"
    assert r["potongan"] == "beli 2 diskon 3%, beli 3 diskon 4%"


def test_tiktok_copy_from_read_back():
    # Shape returned by Get Coupon for the coupon created on 14 Dec 2026 (currency reads as "Rp")
    lama = {"claim_duration": {"end_time": 1799849880, "start_time": 1797257880},
            "discount": {"reduction_amount": {"amount": "4000", "currency": "Rp"}, "type": "AMOUNT_OFF"},
            "display_channels": ["ALL"], "display_type": "REGULAR", "product_ids": ["2", "1"],
            "product_scope": "SPECIFIC_PRODUCTS", "redemption_duration": {"end_time": 1799849880,
                                                                         "start_time": 1797257880, "type": "ABSOLUTE"},
            "target_buyer_segment": "REPEAT_CUSTOMERS",
            "threshold": {"min_spend": {"amount": "220000", "currency": "Rp"}, "type": "MIN_SPEND"},
            "title": "Pembeli berulang Rp4.000 Menengah 14 Des 2026",
            "usage_limits": {"single_buyer_claim_limit": 2, "total_claim_limit": 10}}
    b, r = vp.salin_tiktok(lama, SEKARANG)
    assert b["discount"] == {"type": "AMOUNT_OFF", "reduction_amount": {"amount": "4000", "currency": "IDR"}}
    assert b["threshold"] == {"type": "MIN_SPEND", "min_spend": {"amount": "220000", "currency": "IDR"}}
    assert b["usage_limits"] == {"total_claim_limit": 10, "single_buyer_claim_limit": 2}
    assert b["claim_duration"]["start_time"] == 1799849880 + 60
    assert b["redemption_duration"] == {"type": "ABSOLUTE", **b["claim_duration"]}
    assert b["title"] == "Pembeli berulang Rp4.000 Menengah 13 Jan 2027" and "display_channels" not in b
    with pytest.raises(vp.TidakBisaDiperpanjang):
        vp.salin_tiktok({**lama, "display_type": "LIVE"}, SEKARANG)


def test_reminder_text():
    teks = vp.teks_pengingat([{"marketplace": "lazada", "nama": "Voucher Toko Nov 2026", "berakhir_at": AKHIR}])
    assert "Lazada: Voucher Toko Nov 2026, berakhir 16 Des 2026 pukul 21.32 WIB" in teks
    assert not _POLA_BURUK.search(teks)


def test_replacement_detected_by_kind_and_later_end():
    from types import SimpleNamespace as N
    lama = N(id=1, marketplace="lazada", nama="Voucher Toko Nov 2026", berakhir_at=AKHIR)
    rows = [lama,
            N(id=2, marketplace="lazada", nama="Voucher Pengikut Des 2026", berakhir_at=AKHIR + timedelta(days=28)),
            N(id=3, marketplace="shopee", nama="Voucher Toko Des 2026", berakhir_at=AKHIR + timedelta(days=28))]
    assert vp.pengganti(lama, rows) is None          # other kind, other store
    rows.append(N(id=4, marketplace="lazada", nama="Voucher Toko Des 2026", berakhir_at=AKHIR + timedelta(days=28)))
    assert vp.pengganti(lama, rows).id == 4
