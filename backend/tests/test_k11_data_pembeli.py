"""U17/P4: kunci Shopee di-hash seperti sumber lain; U18: pipeline hanya memproses berkas unggahan."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api import pipeline
from services import shopee_sync
from services.key_helpers import address_key, phone_key


def test_kunci_shopee_di_hash_dan_sama_dengan_sumber_lain():
    k = shopee_sync._phone_key("+62 812-3456-7890")
    assert k == phone_key("081234567890") and "812" not in k
    o = SimpleNamespace(province="Jawa Barat", city="Bandung", district="Coblong",
                        full_address="Jl. Contoh 1", zipcode="40132")
    a = shopee_sync._address_key(o)
    assert a == address_key(province="Jawa Barat", city="Bandung", district="Coblong",
                            detail_address="Jl. Contoh 1")
    assert "Bandung" not in a


def test_pipeline_menolak_berkas_di_luar_folder_upload(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.settings, "UPLOAD_DIR", tmp_path)
    ok = tmp_path / "pesanan_x.xlsx"
    ok.write_bytes(b"x")
    assert pipeline._berkas_upload(str(ok)) == ok.resolve()
    with pytest.raises(HTTPException) as e:
        pipeline._berkas_upload("/etc/passwd")
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        pipeline._berkas_upload(str(tmp_path / ".." / "lain.xlsx"))
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        pipeline._berkas_upload(str(tmp_path / "hilang.xlsx"))
    assert e.value.status_code == 404
