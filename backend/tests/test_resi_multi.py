import io
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from pypdf import PdfReader, PdfWriter

from services import resi_multi


def _pdf(halaman: int) -> bytes:
    w = PdfWriter()
    for _ in range(halaman):
        w.add_blank_page(width=298, height=420)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def test_gabung_pdf_menyatukan_semua_halaman():
    hasil = resi_multi.gabung_pdf([_pdf(1), _pdf(2), _pdf(1)])
    assert len(PdfReader(io.BytesIO(hasil)).pages) == 4


def test_cari_kunci_bersarang():
    d = {"result": {"data": [{"x": 1}, {"pdf_url": "https://a/b.pdf"}]}}
    assert resi_multi._cari(d, "pdf_url") == "https://a/b.pdf"
    assert resi_multi._cari(d, "tidak_ada") is None


def test_pilih_jemput_utamakan_alamat_pickup_dengan_slot():
    prm = {"pickup": {"address_list": [
        {"address_id": 1, "address_flag": ["default_address"], "time_slot_list": [{"pickup_time_id": "a"}]},
        {"address_id": 2, "address_flag": ["pickup_address"], "time_slot_list": []},
        {"address_id": 3, "address_flag": ["pickup_address"], "time_slot_list": [{"pickup_time_id": "b", "time_text": "Besok"}]},
    ]}}
    j = resi_multi._pilih_jemput(prm)
    assert j["address_id"] == 3 and j["pickup_time_id"] == "b"
    assert resi_multi._pilih_jemput({}) is None


def test_token_berubah_bila_slot_atau_status_berubah():
    b = {"status": "READY_TO_SHIP", "jemput": {"address_id": 3, "pickup_time_id": "b"}}
    t = resi_multi._token_shopee("SN1", b)
    assert t == resi_multi._token_shopee("SN1", dict(b))
    assert t != resi_multi._token_shopee("SN1", {**b, "status": "PROCESSED"})
    assert t != resi_multi._token_shopee("SN1", {**b, "jemput": {"address_id": 3, "pickup_time_id": "c"}})
    lz = {"status": "pending", "item": ["1", "2"]}
    assert resi_multi._token_lazada("O1", lz) != resi_multi._token_lazada("O1", {**lz, "item": ["1"]})
