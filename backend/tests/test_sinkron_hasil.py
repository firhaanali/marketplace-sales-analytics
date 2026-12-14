from types import SimpleNamespace

from services.sinkron_hasil import gagal, toko_gagal


def test_shopee_daftar_per_bulan_dengan_satu_gagal():
    hasil = {"1": [{"periode": "2026-11", "saved": 3, "success": True},
                   {"periode": "2026-10", "saved": 0, "success": False}]}
    assert toko_gagal("Shopee", hasil) == ["Shopee 1"]


def test_shopee_daftar_berisi_error_dan_kosong():
    assert gagal([{"periode": "2026-11", "error": "token"}])
    assert gagal([])


def test_shopee_semua_sukses():
    assert toko_gagal("Shopee", {"1": [{"periode": "2026-11", "success": True}]}) == []


def test_lazada_item_gagal_dibaca():
    assert gagal({"records_saved": 5, "orders": 6, "gagal_item": 1})
    assert not gagal({"records_saved": 5, "orders": 5, "gagal_item": 0})
    assert gagal({"error": "timeout"})


def test_objek_sync_result_tiktok():
    assert gagal(SimpleNamespace(success=False))
    assert not gagal(SimpleNamespace(success=True))
