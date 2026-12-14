import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from services import tiktok_affiliate as service


def db_with(*tokens):
    db = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = list(tokens)
    db.execute = AsyncMock(return_value=result)
    return db


def token():
    return SimpleNamespace(shop_cipher="cipher-secret", access_token="token-secret")


@pytest.mark.parametrize("kind,key", [("kolaborasi", "open_collaborations"), ("kreator", "creators"), ("sampel", "sample_applications")])
def test_two_pages_and_whitelist(monkeypatch, kind, key):
    monkeypatch.setattr(service.settings, "TIKTOK_APP_KEY", "key")
    monkeypatch.setattr(service.settings, "TIKTOK_APP_SECRET", "secret")
    requests = []
    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        expected_body = {"search_key": "search-token"} if kind == "kreator" and len(requests) == 2 else {}
        assert json.loads(request.content) == expected_body
        assert request.url.path == service.SEARCHES[service.INDEX[kind]][1]
        page = request.url.params.get("page_token")
        data = [{"id": "1", "status": "NORMAL", "order_id": "2", "sku_name": "sample",
                 "showcase_creator_count": 1, "address": "private-address", "phone": "private-phone", "buyer_name": "private-buyer"}]
        return httpx.Response(200, json={"code": 0, "request_id": "REQ", "data": {key: data if not page else [], "total_count": 1, "next_page_token": "opaque-token" if not page else "", "search_key": "search-token"}})
    client = httpx.AsyncClient
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    db = db_with(token())
    first = asyncio.run(service.cari(db, kind, "", 12))
    second = asyncio.run(service.cari(db, kind, first["halaman_berikutnya"], 12, first["search_key"] or ""))
    assert first["status"] == ("field_tak_dikenal" if kind == "kreator" else "sukses") and second["status"] == "kosong"
    assert requests[1].url.params["page_token"] == "opaque-token"
    assert all(word not in str(first) for word in ("private-address", "private-phone", "private-buyer", "token-secret", "cipher-secret"))
    db.commit.assert_not_called()


@pytest.mark.parametrize("status,code,expected", [(403,105005,"izin_ditolak"), (429,36009002,"dibatasi"), (200,36009002,"dibatasi"), (400,100000,"request_tidak_valid")])
def test_errors_no_retry(monkeypatch, status, code, expected):
    monkeypatch.setattr(service.settings, "TIKTOK_APP_KEY", "key")
    monkeypatch.setattr(service.settings, "TIKTOK_APP_SECRET", "secret")
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(status, json={"code": code, "message": "token-secret"})
    client = httpx.AsyncClient
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    result = asyncio.run(service.cari(db_with(token()), "kolaborasi", "", 12))
    assert result["status"] == expected and result["kode_api"] == code
    assert "token-secret" not in str(result) and len(requests) == 1


def test_timeout(monkeypatch):
    monkeypatch.setattr(service.settings, "TIKTOK_APP_KEY", "key")
    monkeypatch.setattr(service.settings, "TIKTOK_APP_SECRET", "secret")
    def handler(request):
        raise httpx.ReadTimeout("secret")
    client = httpx.AsyncClient
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    assert asyncio.run(service.cari(db_with(token()), "sampel", "", 12))["status"] == "timeout"


@pytest.mark.parametrize("rows", [(), (token(), token()), (SimpleNamespace(shop_cipher=None, access_token="token"),)])
def test_no_token_or_cipher_no_api(monkeypatch, rows):
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kwargs: pytest.fail("must not call API"))
    db = db_with(*rows)
    assert asyncio.run(service.cari(db, "kreator", "", 12))["status"] == "belum_terotorisasi"
    db.commit.assert_not_called()


def test_nested_whitelist_and_preserved_values():
    item = {
        "id": "sample", "status": "PENDING", "order_id": "order", "commission_rate": "0.20",
        "creator": {"nickname": "Creator", "username": "creator", "follower_count": 10,
                    "creator_open_id": "private-id", "avatar_url": "private-avatar",
                    "gmv": {"amount": "12.30", "currency": "IDR", "phone": "private-phone"}},
        "product": {"id": "product", "sku_id": "sku", "sku_name": "blue", "title": "Dress",
                    "sku_image_url": "private-image", "address": "private-address"},
        "buyer_name": "private-buyer",
    }
    clean = service._safe_record("sampel", item)
    assert clean["commission_rate"] == "0.20"
    assert clean["creator"]["gmv"] == {"amount": "12.30", "currency": "IDR"}
    assert clean["product"] == {"id": "product", "sku_id": "sku", "sku_name": "blue", "title": "Dress",
                                "sku_image_url": "private-image"}
    assert clean["creator"]["avatar_url"] == "private-avatar"
    assert all(secret not in str(clean) for secret in ("private-id", "private-phone", "private-address", "private-buyer"))
    assert service._safe_record("kreator", {"unverified": "discard"}) == {}


def test_nested_commission_and_price_not_converted():
    item = {"id": "1", "current_commission": {"rate": 3000, "start_time": 1725334422, "end_time": 1727625600, "unknown": "bad"},
            "product": {"id": "2", "title": "Dress", "original_price": {"currency": "IDR", "minimum_amount": "123.00", "maximum_amount": "456.00", "phone": "bad"}}}
    clean = service._safe_record("kolaborasi", item)
    assert clean["current_commission"] == {"rate": 3000, "start_time": 1725334422, "end_time": 1727625600}
    assert clean["product"]["original_price"] == {"currency": "IDR", "minimum_amount": "123.00", "maximum_amount": "456.00"}
    assert "bad" not in str(clean)


def test_creator_whitelist_drops_private_fields():
    raw = {"nickname": "Creator", "username": "creator", "follower_count": 42,
           "avg_ec_live_uv": 5, "avg_ec_video_view_count": 9,
           "gmv": {"amount": "120", "currency": "IDR", "phone": "private"},
           "live_gmv": {"amount": "30", "currency": "IDR"},
           "video_gmv": {"amount": "90", "currency": "IDR"},
           "gmv_range": {"currency": "IDR", "formatted_range": "100-200", "minimum_amount": "100"},
           "creator_profile": {"creator_level": 2, "phone": "private"},
           "creator_open_id": "private", "avatar": {"url": "https://img/a.jpg", "token": "private"},
           "selection_region": "private", "category_ids": ["601152", {"x": "private"}],
           "top_follower_demographics": {"age_ranges": ["25-34"], "major_gender": {"gender": "FEMALE", "percentage": 0.8},
                                         "phone": "private"}}
    clean = service._safe_record("kreator", raw)
    assert clean["avatar"] == {"url": "https://img/a.jpg"}
    assert clean["category_ids"] == ["601152"]
    assert clean["top_follower_demographics"] == {"age_ranges": ["25-34"], "major_gender": {"gender": "FEMALE", "percentage": 0.8}}
    assert clean["gmv"] == {"amount": "120", "currency": "IDR"}
    assert clean["creator_profile"] == {"creator_level": 2}
    assert clean["gmv_range"]["formatted_range"] == "100-200"
    assert "private" not in str(clean)


def test_creator_two_pages_uses_search_key(monkeypatch):
    monkeypatch.setattr(service.settings, "TIKTOK_APP_KEY", "key")
    monkeypatch.setattr(service.settings, "TIKTOK_APP_SECRET", "secret")
    requests = []
    def handler(request):
        requests.append(request)
        if len(requests) == 2:
            assert request.url.params["page_token"] == "next"
            assert json.loads(request.content) == {"search_key": "search"}
        else:
            assert json.loads(request.content) == {}
        return httpx.Response(200, json={"code": 0, "data": {"creators": [{"nickname": "Test"}], "search_key": "search", "next_page_token": "next" if len(requests) == 1 else ""}})
    client = httpx.AsyncClient
    monkeypatch.setattr(service.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    db = db_with(token())
    first = asyncio.run(service.cari(db, "kreator", "", 12))
    second = asyncio.run(service.cari(db, "kreator", first["halaman_berikutnya"], 12, first["search_key"]))
    assert first["status"] == second["status"] == "sukses"
    assert second["data"] == [{"nickname": "Test"}]
    db.commit.assert_not_called()


def test_saran_sampel_dari_contoh_nyata():
    def s(pengikut, penuh, gmv):
        return service.saran_sampel({"creator": {"follower_count": pengikut, "fulfillment_percentage": penuh,
                                                 "gmv": {"amount": gmv, "currency": "IDR"}}})["keputusan"]
    assert s(691, "100.00", "11571553") == "beri"
    assert s(619, "0", "546303") == "tolak"
    assert s(11405, "98.12", "34924248") == "beri"
    assert s(1000, "32", "3644502") == "pertimbangkan"
    assert s(611, "0", "96677") == "tolak"


def test_saran_sampel_dengan_konteks_penjualan_live_dan_produk():
    from services.tiktok_affiliate import impas_pcs, rasio_komisi, saran_sampel
    assert rasio_komisi("0.1") == 0.1 and rasio_komisi(10) == 0.1 and rasio_komisi(1000) == 0.1
    # harga 100rb, fee 25%, komisi 10%, HPP 50rb -> margin 15rb/pcs -> 4 pcs to repay a 50rb sample
    assert impas_pcs(50_000, 100_000, 0.25, 0.10) == 4
    assert impas_pcs(70_000, 100_000, 0.25, 0.10) == 0
    assert impas_pcs(None, 100_000, 0.25, 0.1) is None
    kecil = {"creator": {"follower_count": 500, "fulfillment_percentage": "60", "gmv": {"amount": "100000", "currency": "IDR"}}}
    assert saran_sampel(kecil)["keputusan"] == "tolak"
    # same small creator, but already sold our products through LIVE -> give
    s = saran_sampel(kecil, {"terjual_kita": 12, "live_pct": 90, "live_sumber": "penjualan produk kita",
                             "produk_pcs_30": 40, "stok": 50, "hpp": 50_000, "impas_pcs": 4})
    assert s["keputusan"] == "beri"
    assert any("12 pcs" in a for a in s["alasan"]) and any("LIVE (90%" in a for a in s["alasan"])
    assert any("≥4 pcs" in a for a in s["alasan"]) and any("40 pcs" in a for a in s["alasan"])
    # good creator, but last units / no margin -> not "beri"
    bagus = {"creator": {"follower_count": 50_000, "fulfillment_percentage": "90", "gmv": {"amount": "5000000", "currency": "IDR"}}}
    assert saran_sampel(bagus)["keputusan"] == "beri"
    assert saran_sampel(bagus, {"stok": 2, "impas_pcs": 0, "hpp": 70_000})["keputusan"] != "beri"


def test_sampel_ditolak_bila_kreator_belum_terbukti_dan_balik_modalnya_jauh():
    """13 Dec 2026: kreator_tiga asked for a Edelweis sample (HPP 93rb, 26 pcs to pay back) with 85% fulfillment,
    GMV 9.6 jt, 0 sales for us and ±150 views per video; the rule said 'beri'."""
    from services.tiktok_affiliate import saran_sampel
    inge = {"creator": {"follower_count": 11560, "fulfillment_percentage": "84.85", "ec_video_view": 89,
                        "gmv": {"amount": "9568017", "currency": "IDR"}}}
    konteks = {"terjual_kita": 0, "produk_pcs_30": 0, "stok": 40, "hpp": 93_000, "impas_pcs": 26}
    s = saran_sampel(inge, konteks)
    assert s["keputusan"] == "tolak"
    assert any("perlu ≥26 pcs" in a for a in s["alasan"]) and any("tayangan video jualannya 89" in a for a in s["alasan"])
    # a cheap payback is still worth a try for the same creator
    assert saran_sampel(inge, {**konteks, "impas_pcs": 6})["keputusan"] == "beri"
    # and a creator who already sells for us still gets the expensive sample
    assert saran_sampel(inge, {**konteks, "terjual_kita": 12})["keputusan"] == "beri"
