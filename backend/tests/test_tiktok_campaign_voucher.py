"""TikTok campaign page (202611 reads), the pending-confirmation and sample alerts, and the coupon body."""
from datetime import datetime, timezone

import pytest

from services import tiktok_campaign as tc
from services import tiktok_voucher_tulis as tv
from services.tiktok_affiliate import teks_sampel
from tests.test_teks_peringatan import _POLA_BURUK

SEKARANG = datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc)


def _c(id_, ikut=False, tutup="2026-12-31T16:59:59.000Z", buka=None, blok=None, menunggu=0):
    c = {"id": id_, "title": f"Campaign {id_} ", "type": "PRODUCT", "subtypes": ["FLASH_SALE"], "has_joined": ikut,
         "registration_period": {"end_time": tutup, **({"start_time": buka} if buka else {})},
         "pending_registration_statistics": {"total_count": menunggu}}
    if blok:
        c["registration_summary"] = {"registration_block_reason": {"code": blok}}
    return c


GRUP = [{"title": "Tokopedia & TikTok Shop 2026", "campaigns": [
    _c("1"), _c("2", ikut=True), _c("3", blok="REGISTERED_SAME_TYPE"), _c("4", tutup="2026-12-01T00:00:00.000Z"),
    _c("5", buka="2027-01-02T00:00:00.000Z"), _c("6", tutup="2026-12-19T16:59:59.000Z", menunggu=1)]}]
TERDAFTAR = [
    {"id": "2", "title": "Voucher Boost", "type": "PRODUCT", "campaign_status": "ACTIVE",
     "registration_statistics": {"approved_count": 53, "expired_count": 50, "registered_count": 103,
                                 "scheduled_count": 52, "rejected_count": 0}},
    {"id": "9", "title": "Lama", "type": "PRODUCT", "campaign_status": "EXPIRED"},
]


def test_joined_campaigns_with_only_expired_products_sort_last():
    habis = {"id": "7", "title": "Flash Sale", "type": "PRODUCT", "campaign_status": "ACTIVE",
             "registration_statistics": {"registered_count": 43, "expired_count": 43}}
    d = tc.susun([], [habis] + TERDAFTAR, [], {}, SEKARANG)
    assert [(c["id"], c["hidup"]) for c in d["berjalan"]] == [("2", 105), ("7", 0)]
MENUNGGU = [{"product_campaign_id": "6", "product_campaign_title": "2026 Flash Sale TikTok (Stok Terbuka)",
             "product_id": "1000000000000000007",
             "product_title": "TOKO CONTOH GARDENIA | Setelan Crop Top & Kulot Wanita",
             "register_time": "2025-12-01T06:23:41.869Z", "registration_id": "7000000000000000008",
             "registration_source": "OPS_REGISTER", "registration_status": "PENDING_CONFIRMATION"}]


def test_susun_open_joined_and_pending():
    d = tc.susun(GRUP, TERDAFTAR, MENUNGGU, {"active_count": 13, "all_count": 41}, SEKARANG)
    # joined, blocked, closed and not-yet-open campaigns are not "open"; earliest deadline first
    assert [c["id"] for c in d["terbuka"]] == ["6", "1"]
    assert d["terbuka"][1]["judul"] == "Campaign 1" and d["terbuka"][1]["grup"] == "Tokopedia & TikTok Shop 2026"
    assert [c["id"] for c in d["berjalan"]] == ["2"] and d["berjalan"][0]["hidup"] == 105
    assert d["berjalan"][0]["statistik"] == {"registered": 103, "approved": 53, "scheduled": 52, "rejected": 0,
                                             "expired": 50}
    m = d["menunggu"][0]
    assert (m["produk"], m["sumber"], m["daftar_sampai"]) == ("GARDENIA", "OPS_REGISTER", "2026-12-19T16:59:59.000Z")
    assert d["jumlah"] == {"aktif": 13, "semua": 41, "selesai": None, "akan_datang": None}


def test_pending_alert_text():
    d = tc.susun(GRUP, [], MENUNGGU, {}, SEKARANG)
    teks = tc.teks_menunggu(d["menunggu"])
    assert "GARDENIA di 2026 Flash Sale TikTok (Stok Terbuka) (didaftarkan tim TikTok, sejak 1 Des 2025, " \
           "pendaftaran ditutup 19 Des 2026)" in teks
    assert not _POLA_BURUK.search(teks)


def test_sample_alert_text():
    teks = teks_sampel([{"id": "1", "creator": {"username": "kreator_tiga"},
                         "product": {"title": "TOKO CONTOH Edelweis | Dress", "sku_name": "Hitam, M"},
                         "approve_expiration_time": 1765900800,
                         "saran": {"keputusan": "tolak", "alasan": ["Pemenuhan 40%, sering tidak membuat konten"]}}])
    assert "kreator_tiga minta Edelweis (Hitam, M). Saran: tolak." in teks
    assert "Putuskan sebelum 16 Des 2025 pukul 23.00 WIB." in teks
    assert not _POLA_BURUK.search(teks)


SARAN = {"tier_label": "Premium (≥ Rp200 rb)", "pct": 5.5, "nominal": 12000, "min_belanja": 250000,
         "batas_per_pembeli": 2, "kuota_30hari": 20, "diikutkan": ["Freesia", "Edelweis"]}
MULAI = int(datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc).timestamp())


def test_coupon_body_repeat_buyers():
    b = tv.susun_body("pembeli_berulang", {**SARAN, "min_belanja": 200000}, ["22", "11", "22"], MULAI)
    assert b["title"] == "Pembeli berulang 5% Premium 14 Des 2026"
    assert b["target_buyer_segment"] == "REPEAT_CUSTOMERS" and b["display_type"] == "REGULAR"
    assert b["product_scope"] == "SPECIFIC_PRODUCTS" and b["product_ids"] == ["11", "22"]
    # 5.5% rounds DOWN to a whole percent, capped at the recommended Rupiah amount
    assert b["discount"] == {"type": "PERCENT_OFF", "percentage": "5",
                             "max_discount": {"amount": "12000", "currency": "IDR"}}
    assert b["threshold"] == {"type": "MIN_SPEND", "min_spend": {"amount": "200000", "currency": "IDR"}}
    assert b["usage_limits"] == {"total_claim_limit": 20, "single_buyer_claim_limit": 2}
    assert b["claim_duration"] == {"start_time": MULAI, "end_time": MULAI + 30 * 86400}
    assert b["redemption_duration"]["type"] == "ABSOLUTE"
    assert tv.kunci_idempoten(b) == tv.kunci_idempoten(dict(b))


def test_cap_that_always_binds_becomes_a_fixed_amount():
    # 14 Dec 2026, refused with 17029112: 3% of the Rp220.000 minimum is Rp6.600, above the Rp4.000 cap, so every
    # qualifying basket gets Rp4.000: send that amount instead of a percentage
    b = tv.susun_body("pembeli_berulang", {**SARAN, "pct": 3, "nominal": 4000, "min_belanja": 220000,
                                           "tier_label": "Menengah (Rp100–199 rb)", "kuota_30hari": 10}, ["1"], MULAI)
    assert b["discount"] == {"type": "AMOUNT_OFF", "reduction_amount": {"amount": "4000", "currency": "IDR"}}
    assert b["title"] == "Pembeli berulang Rp4.000 Menengah 14 Des 2026"
    assert tv.maks_per_pakai(b) == 4000


def test_coupon_body_new_buyers_one_claim_and_whole_shop_label():
    b = tv.susun_body("pelanggan_baru", {**SARAN, "tier_label": "Seluruh toko", "batas_per_pembeli": 3}, ["1"], MULAI)
    assert b["usage_limits"]["single_buyer_claim_limit"] == 1
    assert b["title"] == "Pelanggan baru Rp12.000 14 Des 2026"


@pytest.mark.parametrize("kode,saran,ids,pesan", [
    ("ulasan", SARAN, ["1"], "belum bisa dibuat"),
    ("voucher", {**SARAN, "pct": 0.5}, ["1"], "di bawah 1%"),
    ("voucher", SARAN, [], "Tidak ada produk"),
    ("voucher", {**SARAN, "kuota_30hari": 0}, ["1"], "tidak lengkap"),
])
def test_coupon_body_refuses(kode, saran, ids, pesan):
    with pytest.raises(ValueError, match=pesan):
        tv.susun_body(kode, saran, ids, MULAI)


def test_uncertain_outcomes():
    assert tv.tidak_pasti("TikTok API error [/x]: code=36009003 message=Internal error")
    assert tv.tidak_pasti("TikTok API HTTP 500 [/x]: boom")
    assert not tv.tidak_pasti("TikTok API error [/x]: code=17029004 message=Promotion name must be unique")


def _sku(sid, harga, normal=None, warna="Hitam"):
    x = {"sku_id": sid, "campaign_price": {"amount": str(harga), "currency": "IDR"},
         "sales_attributes": [{"name": "Warna", "value_name": warna}], "reserved_stock": {"quantity": 5}}
    if normal:
        x["retail_price"] = {"amount": str(normal), "currency": "IDR"}
    return x


def test_pending_registration_advice_from_profit():
    peta = {"1": {"seller_sku": "GARDENIA-Hitam-M", "harga": 189000}, "2": {"seller_sku": "GARDENIA-Krem-M", "harga": 189000}}
    hpp = {"GARDENIA-Hitam-M": 90000, "GARDENIA-Krem-M": 90000}
    # 149.000 x (1 - 0,33) - 90.000 = 9.830 per pcs: still profitable
    n = tc.nilai_sku([_sku("1", 149000, 189000), _sku("2", 149000, 189000, "Krem")], peta, hpp, 0.33)
    assert n["saran"] == "setujui" and n["laba"] == [9830, 9830] and n["harga_normal"] == [189000, 189000]
    assert n["sku"][0]["stok_dikunci"] == 5 and n["sku"][0]["varian"] == "Hitam"
    # one variant at 119.000 loses 10.270 per pcs: refuse
    n = tc.nilai_sku([_sku("1", 149000), _sku("2", 119000, warna="Krem")], peta, hpp, 0.33)
    assert n["saran"] == "tolak" and n["alasan"] == "1 dari 2 varian rugi di harga campaign"
    assert n["harga_normal"] == [189000, 189000]          # from the snapshot when TikTok omits it
    # no HPP: cannot judge
    assert tc.nilai_sku([_sku("1", 149000)], peta, {}, 0.33)["saran"] == "cek"
    assert tc.nilai_sku([{"sku_id": "1"}], peta, hpp, 0.33)["saran"] == "cek"


def test_pending_alert_includes_price_and_advice():
    d = tc.susun(GRUP, [], MENUNGGU, {}, SEKARANG)
    d["menunggu"][0]["nilai"] = tc.nilai_sku([_sku("1", 119000, 189000)], {"1": {"seller_sku": "S"}}, {"S": 90000}, 0.33)
    teks = tc.teks_menunggu(d["menunggu"])
    assert "Harga campaign dari TikTok Rp119.000 (harga normal Rp189.000), laba per pcs -Rp10.270. " \
           "Saran: tolak, 1 dari 1 varian rugi di harga campaign." in teks
    assert not _POLA_BURUK.search(teks)


def test_tiktok_blocker_explained_in_indonesian():
    n = tc.nilai_sku([], {}, {}, 0.33, ["Product sales must be >= abc in the last 30 days"])
    assert n["saran"] == "tolak"
    assert n["alasan"] == "Belum memenuhi syarat TikTok: penjualan produk 30 hari terakhir masih di bawah batas campaign"
    assert tc.terjemah_alasan("Product sales must be >= 5 in the last 30 days").endswith("minimal 5 pcs")
    assert tc.terjemah_alasan("Something new") == "Something new"
    assert tc._teks_nilai(n).startswith("Saran: tolak. Belum memenuhi syarat TikTok")
