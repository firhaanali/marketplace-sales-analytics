"""App Shopee kedua (Affiliate): kredensial & token terpisah dari app utama."""
from types import SimpleNamespace

import asyncio

import pytest


def test_kredensial_app_terpisah(monkeypatch):
    from config.settings import settings
    from services import shopee_client as sc
    monkeypatch.setattr(settings, "SHOPEE_PARTNER_ID", 111)
    monkeypatch.setattr(settings, "SHOPEE_PARTNER_KEY", "kunci-utama")
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_ID", 222)
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_KEY", "kunci-ams")
    assert sc.kredensial_app("utama") == ("shopee", 111, "kunci-utama")
    assert sc.kredensial_app("ams") == ("shopee_ams", 222, "kunci-ams")


def test_from_db_ams_menolak_bila_belum_dikonfigurasi(monkeypatch):
    from config.settings import settings
    from services.shopee_client import ShopeeClient
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_ID", 0)
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_KEY", "")
    with pytest.raises(ValueError, match="belum dikonfigurasi"):
        asyncio.run(ShopeeClient.from_db(None, "1", app="ams"))


def test_refresh_token_ams_memakai_kunci_ams(monkeypatch):
    from config.settings import settings
    from services import shopee_client as sc
    monkeypatch.setattr(settings, "SHOPEE_PARTNER_ID", 111)
    monkeypatch.setattr(settings, "SHOPEE_PARTNER_KEY", "kunci-utama")
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_ID", 222)
    monkeypatch.setattr(settings, "SHOPEE_AMS_PARTNER_KEY", "kunci-ams")
    terlihat = {}

    class Resp:
        is_success = True
        def json(self): return {"access_token": "a2", "refresh_token": "r2", "expire_in": 14400}

    class Klien:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, params=None, json=None):
            terlihat["params"], terlihat["json"] = params, json
            return Resp()

    class Db:
        async def commit(self): pass

    monkeypatch.setattr(sc.httpx, "AsyncClient", Klien)
    tok = SimpleNamespace(marketplace="shopee_ams", refresh_token="r1", shop_id="9",
                          access_token="a1", expires_at=None, refresh_expires_at=None,
                          raw_response=None, updated_at=None)
    asyncio.run(sc._do_refresh(Db(), tok))
    assert terlihat["params"]["partner_id"] == 222
    assert terlihat["json"]["partner_id"] == 222
    assert tok.access_token == "a2"

    terlihat.clear()
    tok2 = SimpleNamespace(marketplace="shopee", refresh_token="r1", shop_id="9",
                           access_token="a1", expires_at=None, refresh_expires_at=None,
                           raw_response=None, updated_at=None)
    asyncio.run(sc._do_refresh(Db(), tok2))
    assert terlihat["params"]["partner_id"] == 111


def test_penjadwal_token_menyertakan_shopee_ams():
    import inspect
    from services import token_refresh
    src = inspect.getsource(token_refresh.refresh_expiring_tokens)
    assert '"shopee_ams"' in src


def test_callback_ams_hanya_menerima_toko_yang_terhubung():
    from api.shopee_ams_oauth import toko_dikenal

    class Hasil:
        def __init__(self, ada): self.ada = ada
        def first(self): return (1,) if self.ada else None

    class Db:
        def __init__(self, ada): self.ada = ada
        async def execute(self, q): return Hasil(self.ada)

    assert asyncio.run(toko_dikenal(Db(True), 100000001)) is True
    assert asyncio.run(toko_dikenal(Db(False), 999)) is False


def test_callback_utama_menolak_toko_asing_tapi_menerima_sambung_ulang(monkeypatch):
    from config.settings import settings
    from api.shopee_oauth import toko_boleh_terhubung
    monkeypatch.setattr(settings, "SHOPEE_SHOP_IDS_DIIZINKAN", "777, 888")

    class Hasil:
        def __init__(self, baris): self.baris = baris
        def scalars(self): return self
        def all(self): return self.baris

    class Db:
        def __init__(self, baris): self.baris = baris
        async def execute(self, q): return Hasil(self.baris)

    ada = Db(["100000001"])
    assert asyncio.run(toko_boleh_terhubung(ada, 100000001)) is True
    assert asyncio.run(toko_boleh_terhubung(ada, 999)) is False
    assert asyncio.run(toko_boleh_terhubung(ada, 777)) is True
    assert asyncio.run(toko_boleh_terhubung(Db([]), 999)) is True


def test_otorisasi_akun_utama_memakai_daftar_toko_dari_token():
    from api.shopee_ams_oauth import toko_dari_token
    assert toko_dari_token({"shop_id_list": [100000001, 111]}, None) == [100000001, 111]
    assert toko_dari_token({"shop_id_list": [100000001]}, 222) == [222]
    assert toko_dari_token({}, None) == []
