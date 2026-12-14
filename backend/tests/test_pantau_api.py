"""Weekly diff of the marketplaces' official API lists (14 Dec 2026)."""
from services import pantau_api as pa
from tests.test_teks_peringatan import _POLA_BURUK


def test_parsers():
    tt = {"data": {"document_tree": [
        {"document_id": "a", "parent_id": "", "name": "API Reference"},
        {"document_id": "p", "parent_id": "a", "name": "Promotion"},
        {"document_id": "c", "parent_id": "p", "name": "Create Coupon", "is_api_doc": True,
         "document_path": "create-coupon-202611"}]}}
    assert pa.daftar_tiktok(tt) == {"create-coupon-202611": ["Create Coupon", "Promotion"]}
    sh = {"modules": [{"module_name": "AMS", "items": [{"name": "v2.ams.x", "type": 1}, {"name": "Guide", "type": 2}]}]}
    assert pa.daftar_shopee(sh) == {"v2.ams.x": ["v2.ams.x", "AMS"]}
    lz = {"data": [{"name": "Sponsored Affiliate API", "apiList": [{"path": "/affiliate/sa/x", "title": "SAX"}]}]}
    assert pa.daftar_lazada(lz) == {"/affiliate/sa/x": ["SAX", "Sponsored Affiliate API"]}


def test_diff_new_version_is_not_a_removal():
    lama = {"get-coupon-202406": ["Get Coupon", "Promotion"], "old-api-202309": ["Old", "Seller"]}
    baru = {"get-coupon-202611": ["Get Coupon", "Promotion"], "create-coupon-202611": ["Create Coupon", "Promotion"]}
    d = pa.bandingkan(lama, baru)
    assert [(x["kunci"], x["versi_baru"]) for x in d["baru"]] == [("create-coupon-202611", False),
                                                                   ("get-coupon-202611", True)]
    assert [x["kunci"] for x in d["hilang"]] == ["old-api-202309"]


def test_text():
    d = pa.bandingkan({}, {"create-coupon-202611": ["Create Coupon", "Promotion"]})
    teks = pa.teks_perubahan({"tiktok": d, "shopee": {"baru": [], "hilang": []}})
    assert "TikTok: 1 baru, 0 hilang" in teks and "Shopee" not in teks
    assert "https://partner.tiktokshop.com/docv2/page/create-coupon-202611" in teks
    assert not _POLA_BURUK.search(teks)
