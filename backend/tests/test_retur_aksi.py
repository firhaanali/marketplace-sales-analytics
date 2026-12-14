import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services import retur_aksi  # noqa: E402
from services.retur_aksi import keputusan_tiktok  # noqa: E402


def test_keputusan_dari_aksi_berikutnya_tiktok():
    aksi = [{"action": "SELLER_RESPOND_RECEIVE_PACKAGE", "deadline": 1}]
    assert keputusan_tiktok(aksi, True) == "APPROVE_RECEIVED_PACKAGE"
    assert keputusan_tiktok(aksi, False) == "REJECT_RECEIVED_PACKAGE"
    assert keputusan_tiktok([{"action": "SELLER_RESPOND_REFUND"}], True) == "APPROVE_REFUND"


def test_tanpa_aksi_penjual_tidak_ada_keputusan():
    assert keputusan_tiktok([], True) is None
    assert keputusan_tiktok([{"action": "BUYER_SHIP"}], False) is None


def test_alasan_shopee_dari_bentuk_nyata():
    from services.retur_aksi import alasan_shopee
    tanpa = alasan_shopee({"dispute_reason": 46, "dispute_requirement": "", "evidence_module_list": None})
    assert tanpa == {"kode": "46", "teks": "Alasan 46 (tanpa syarat bukti)", "wajib_foto": False}
    wajib = alasan_shopee({"dispute_reason": 47, "evidence_module_list": [
        {"module_index": 1, "requirement": "Kondisi kemasan paket saat diterima", "is_required": True}]})
    assert wajib["wajib_foto"] and "Kondisi kemasan" in wajib["teks"]
    assert alasan_shopee({"x": 1}) is None


def test_url_gambar_shopee_utamakan_region_id():
    d = {"response": {"image_info_list": [{"image_info": {"image_id": "abc", "image_url_list": [
        {"image_url_region": "SG", "image_url": "https://cf.shopee.sg/file/abc"},
        {"image_url_region": "ID", "image_url": "https://cf.shopee.co.id/file/abc"}]}}]}}
    assert retur_aksi.url_gambar_shopee(d) == "https://cf.shopee.co.id/file/abc"
    assert retur_aksi.url_gambar_shopee({"response": {}}) is None
