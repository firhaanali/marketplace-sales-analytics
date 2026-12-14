import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api import lazada_sync
from api.lazada_sync import pratinjau_publish
from services.lazada_publish import periksa_hpp_listing, susun_payload
from services import hpp_lookup


@pytest.mark.parametrize("missing_price", [None, 0, -1, float('nan')])
def test_missing_variant_price_blocks_listing_instead_of_using_default(missing_price):
    detail = {
        "title": "Produk uji", "main_images": [{"url": "https://example.invalid/image"}],
        "skus": [{"seller_sku": "Test-Merah-M"}, {"seller_sku": "Test-Biru-M"}],
    }
    result = susun_payload(detail, "1", {"Test-Merah-M": 100_000, "Test-Biru-M": missing_price, "_default": 100_000})
    assert result["sku"][1]["price"] != 100_000
    assert any("Test-Biru-M" in problem for problem in result["kurang"])
    assert all(sku["quantity"] == 0 for sku in result["sku"])

    complete = susun_payload(detail, "1", {"Test-Merah-M": 100_000, "Test-Biru-M": 110_000})
    assert complete["kurang"] == []


def test_missing_sku_and_duplicate_variants_block_listing():
    detail = {
        "title": "Produk uji", "main_images": [{"url": "https://example.invalid/image"}],
        "skus": [
            {"seller_sku": "Test-Merah-M"},
            {"seller_sku": "Test-MERAH-M"},
            {"id": "variant-3"},
        ],
    }
    result = susun_payload(detail, "1", {"Test-Merah-M": 100_000})
    assert result["varian_dilewati"] == 2
    assert result["varian_bermasalah"] == ["Test-MERAH-M", "tanpa SKU (id: variant-3)"]
    assert any("varian tidak dapat disalin" in problem for problem in result["kurang"])


def test_preview_includes_all_variants_and_requires_title():
    detail = {
        "title": "", "main_images": [{"url": "https://example.invalid/image"}],
        "skus": [{"seller_sku": f"Test-Warna{i}-M"} for i in range(10)],
    }
    result = susun_payload(detail, "1", {f"Test-Warna{i}-M": 100_000 for i in range(10)})
    assert len(result["sku"]) == result["jumlah_sku"] == 10
    assert "judul produk" in result["kurang"]


@pytest.mark.parametrize("cost,price,status", [
    (None, 100, "hpp_tidak_tersedia"), (0, 100, "hpp_tidak_tersedia"),
    (float('nan'), 100, "hpp_tidak_tersedia"), (101, 100, "harga_di_bawah_hpp"),
    (100, 0, "harga_tidak_valid"), (100, 100, "belum_hitung_biaya"),
])
def test_hpp_guard_uses_original_sku_and_does_not_claim_profit(cost, price, status):
    item = {"SellerSku": "generated-sku", "sku_sumber": "source-sku", "price": price}
    detail, errors = periksa_hpp_listing([item], {"source-sku": cost})
    assert detail[0]["status"] == status
    assert detail[0]["hpp"] == (None if status == "hpp_tidak_tersedia" else cost)
    assert bool(errors) == (status != "belum_hitung_biaya")


def test_execute_stops_before_connecting_when_preview_is_incomplete(monkeypatch):
    monkeypatch.setattr(lazada_sync, "pratinjau_publish", AsyncMock(return_value={"kurang": ["hpp_tidak_tersedia"]}))
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        asyncio.run(lazada_sync._eksekusi_publish("test", "1", None, db))
    assert error.value.status_code == 422
    assert "hpp_tidak_tersedia" in error.value.detail
    db.execute.assert_not_called()


def test_preview_adds_missing_hpp_to_blockers(monkeypatch):
    item = SimpleNamespace(tiktok_product_id='1', seller_sku='Test-Merah-M', price=100,
                           original_price=100, stock_available=1, product_name='Test')
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(all=lambda: [item]))
    db.commit = AsyncMock()
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client._get = AsyncMock(return_value={'title': 'Test', 'main_images': [{'url': 'https://example.invalid/a'}],
                                          'skus': [{'seller_sku': 'Test-Merah-M'}]})
    monkeypatch.setitem(sys.modules, 'services.tiktok_client', SimpleNamespace(TikTokClient=SimpleNamespace(from_db=AsyncMock(return_value=client))))
    monkeypatch.setitem(sys.modules, 'services.tiktok_sync', SimpleNamespace(get_connected_shop_ids=AsyncMock(return_value=['shop'])))
    monkeypatch.setattr(hpp_lookup, 'get_hpp_bulk', AsyncMock(return_value={}))
    result = asyncio.run(pratinjau_publish(kunci='test', kategori='1', db=db))
    assert result['pemeriksaan_hpp'][0]['status'] == 'hpp_tidak_tersedia'
    assert any('hpp_tidak_tersedia' in issue for issue in result['kurang'])


@pytest.mark.parametrize("ids", [["1", "2"], ["1", None]])
def test_ambiguous_source_products_are_rejected_before_marketplace_calls(ids):
    rows = [SimpleNamespace(tiktok_product_id=pid, seller_sku=f"Test-Warna{i}-M")
            for i, pid in enumerate(ids)]
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(all=lambda: rows))
    with pytest.raises(HTTPException) as error:
        asyncio.run(pratinjau_publish(kunci="test", kategori="1", db=db))
    assert error.value.status_code == 422
    assert "produk TikTok" in error.value.detail


def test_same_sku_with_different_prices_is_rejected_before_marketplace_calls():
    rows = [SimpleNamespace(tiktok_product_id='1', seller_sku='Test-Merah-M', price=p) for p in (100, 120)]
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(all=lambda: rows))
    with pytest.raises(HTTPException) as error:
        asyncio.run(pratinjau_publish(kunci='test', kategori='1', db=db))
    assert error.value.status_code == 422
    assert 'beberapa harga' in error.value.detail


_ATRIBUT_ATASAN = [
    {"name": "name", "is_mandatory": 1, "attribute_type": "normal"},
    {"name": "pattern", "label": "Motif", "is_mandatory": 1, "attribute_type": "normal",
     "input_type": "singleSelect", "options": [{"name": "Polos"}, {"name": "Garis"}]},
    {"name": "neck_style", "label": "Bentuk Leher", "is_mandatory": "1", "attribute_type": "normal",
     "input_type": "text"},
    {"name": "color_family", "is_mandatory": 1, "attribute_type": "sku"},
    {"name": "fit_type", "is_mandatory": 0, "attribute_type": "normal"},
]


def test_mandatory_category_attributes_block_until_filled_with_valid_option():
    from services.lazada_publish import periksa_atribut_wajib
    rincian, masalah = periksa_atribut_wajib(_ATRIBUT_ATASAN, {})
    assert [r["kunci"] for r in rincian] == ["pattern", "neck_style"]
    assert len(masalah) == 2 and "Motif" in masalah[0]

    _, masalah = periksa_atribut_wajib(_ATRIBUT_ATASAN, {"pattern": "Bunga", "neck_style": "Bulat"})
    assert masalah == ["atribut Motif (pattern) bukan pilihan Lazada: Bunga"]

    _, masalah = periksa_atribut_wajib(_ATRIBUT_ATASAN, {"pattern": "Polos", "neck_style": "Bulat"})
    assert masalah == []


def test_filled_attributes_are_sent_in_payload():
    detail = {"title": "Produk uji", "main_images": [{"url": "https://example.invalid/a"}],
              "skus": [{"seller_sku": "Test-Merah-M"}]}
    xml = susun_payload(detail, "1", {"Test-Merah-M": 100_000},
                        atribut_tambahan={"pattern": "Polos"})["payload_xml"]
    assert "<pattern>Polos</pattern>" in xml


@pytest.mark.parametrize("raw", ["bukan json", "[1, 2]"])
def test_invalid_attribute_json_is_rejected(raw):
    with pytest.raises(HTTPException) as error:
        lazada_sync._baca_atribut(raw)
    assert error.value.status_code == 400


def test_deactivated_old_listing_does_not_make_source_ambiguous(monkeypatch):
    rows = [
        SimpleNamespace(tiktok_product_id='lama', seller_sku='Test-Merah-M', price=90,
                        original_price=90, stock_available=0, product_name='Test', status='DEACTIVATED'),
        SimpleNamespace(tiktok_product_id='baru', seller_sku='Test-Merah-M', price=100,
                        original_price=100, stock_available=5, product_name='Test', status='ACTIVATE'),
    ]
    db = MagicMock()
    db.execute = AsyncMock(return_value=MagicMock(all=lambda: rows))
    db.commit = AsyncMock()
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client._get = AsyncMock(return_value={'title': 'Test', 'main_images': [{'url': 'https://example.invalid/a'}],
                                          'skus': [{'seller_sku': 'Test-Merah-M'}]})
    monkeypatch.setitem(sys.modules, 'services.tiktok_client', SimpleNamespace(TikTokClient=SimpleNamespace(from_db=AsyncMock(return_value=client))))
    monkeypatch.setitem(sys.modules, 'services.tiktok_sync', SimpleNamespace(get_connected_shop_ids=AsyncMock(return_value=['shop'])))
    monkeypatch.setattr(hpp_lookup, 'get_hpp_bulk', AsyncMock(return_value={}))
    result = asyncio.run(pratinjau_publish(kunci='test', kategori='1', db=db))
    assert result['tiktok_product_id'] == 'baru'
    assert result['_harga'] == {'Test-Merah-M': 100.0}


def test_category_outside_lazada_suggestion_blocks_preview(monkeypatch):
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)

    async def request(path, params):
        if path == "/category/attributes/get":
            return {"data": []}
        return {"data": {"categorySuggestions": [{"categoryId": 14942, "categoryPath": "Atasan"}]}}

    client._request = AsyncMock(side_effect=request)
    monkeypatch.setitem(sys.modules, 'services.lazada_client', SimpleNamespace(LazadaClient=SimpleNamespace(from_db=AsyncMock(return_value=client))))
    monkeypatch.setitem(sys.modules, 'services.lazada_sync', SimpleNamespace(get_connected_shop_ids=AsyncMock(return_value=['lz'])))
    db = MagicMock()
    db.commit = AsyncMock()

    kurang = []
    _, saran = asyncio.run(lazada_sync._atribut_kategori(db, "42014401", {}, kurang, "Kemeja Brokat"))
    assert saran == [{"id": 14942, "nama": "Atasan"}]
    assert any("bukan saran Lazada" in k for k in kurang)

    kurang = []
    asyncio.run(lazada_sync._atribut_kategori(db, "14942", {}, kurang, "Kemeja Brokat"))
    assert kurang == []


def test_move_category_payload_keeps_item_and_skus_only():
    from services.lazada_publish import susun_pindah_kategori
    item = {"item_id": 1, "skus": [{"SkuId": 11, "SellerSku": "A-Merah", "color_family": "Merah",
                                    "size": "All Size", "price": 100000, "quantity": 5}]}
    xml = susun_pindah_kategori(item, "6560", {"fa_pattern": "Plain"})
    assert "<ItemId>1</ItemId><PrimaryCategory>6560</PrimaryCategory>" in xml
    assert "<SkuId>11</SkuId><SellerSku>A-Merah</SellerSku>" in xml
    assert "<fa_pattern>Plain</fa_pattern>" in xml
    assert "price" not in xml and "quantity" not in xml and "Image" not in xml


def test_masih_aktif_hanya_ongoing_dan_not_start():
    from api.lazada_write import masih_aktif
    assert masih_aktif("ONGOING") and masih_aktif("not_start")
    assert not masih_aktif("FINISH") and not masih_aktif(None) and not masih_aktif("DEACTIVATED")
