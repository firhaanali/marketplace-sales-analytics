import asyncio
import json

import pytest

from services import push_notif


@pytest.fixture(autouse=True)
def _lupakan_salinan_memori(monkeypatch):
    monkeypatch.setattr(push_notif, "_dikabari", {"dimuat": False, "isi": None})


class _DB:
    def __init__(self):
        self.nilai = None
        self.terkirim = []

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if sql.startswith("SELECT nilai FROM push_state"):
            v = self.nilai
            return type("R", (), {"scalar_one_or_none": lambda _s: v})()
        if "pesanan_dikabari" in sql and sql.startswith("INSERT"):
            self.nilai = params["v"]
        return None

    async def commit(self):
        pass


def test_tandai_dikabari_urut_tanpa_ganda_dan_dibatasi(monkeypatch):
    monkeypatch.setattr(push_notif, "_MAKS_DIKABARI", 3)
    db = _DB()
    asyncio.run(push_notif.tandai_dikabari(db, ["tiktok:1", "tiktok:2"]))
    asyncio.run(push_notif.tandai_dikabari(db, ["tiktok:2", "shopee:9", "lazada:5"]))
    assert json.loads(db.nilai) == ["tiktok:2", "shopee:9", "lazada:5"]


def test_dikabari_dibaca_dari_db_sekali_saja():
    db = _DB()
    db.nilai = json.dumps(["tiktok:1"])
    asyncio.run(push_notif.ambil_dikabari(db))
    db.nilai = json.dumps(["diubah:di_luar"])
    assert asyncio.run(push_notif.ambil_dikabari(db)) == {"tiktok:1"}
    asyncio.run(push_notif.tandai_dikabari(db, ["shopee:2"]))
    assert asyncio.run(push_notif.ambil_dikabari(db)) == {"tiktok:1", "shopee:2"}


def test_kabari_menandai_lalu_mengirim(monkeypatch):
    db = _DB()
    dikirim = {}

    async def kirim(_db, judul, isi, **_k):
        dikirim.update(judul=judul, isi=isi)
        return {"terkirim": 1}
    monkeypatch.setattr(push_notif, "kirim", kirim)
    asyncio.run(push_notif.kabari(db, [{"marketplace": "tiktok", "order_id": "7", "produk": "TOKO CONTOH Seruni | Set",
                                        "qty": 1, "nilai": 81900}]))
    assert json.loads(db.nilai) == ["tiktok:7"]
    assert dikirim == {"judul": "Pesanan baru", "isi": "Seruni ×1 · Rp 81.900"}


def test_kabari_menyebut_tenggat_kirim_instan(monkeypatch):
    import time
    db = _DB()
    dikirim = {}

    async def kirim(_db, judul, isi, **_k):
        dikirim.update(judul=judul)
        return {"terkirim": 1}
    monkeypatch.setattr(push_notif, "kirim", kirim)
    batas = int(time.time()) + 3 * 3600
    asyncio.run(push_notif.kabari(db, [{"marketplace": "shopee", "order_id": "9", "produk": "Orkid",
                                        "qty": 1, "nilai": 100000, "batas_kirim": batas}]))
    assert dikirim["judul"].startswith("Pesanan baru · kirim sebelum ")

    asyncio.run(push_notif.kabari(db, [{"marketplace": "shopee", "order_id": "10", "produk": "Orkid",
                                        "qty": 1, "nilai": 100000, "batas_kirim": batas + 2 * 86400}]))
    assert dikirim["judul"] == "Pesanan baru"
