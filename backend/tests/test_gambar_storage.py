import asyncio
from types import SimpleNamespace

from api import catalog
from services import gambar_storage

REF = "abcdefghijklmnopqrst"


class _Hasil:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def one(self):
        return self.rows[0]


class _Db:
    def __init__(self, rows):
        self.rows = rows
        self.update = []

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if sql.startswith("update"):
            self.update.append(params["id"])
            return _Hasil([])
        if "count(*)" in sql:
            return _Hasil([SimpleNamespace(total=2, di_storage=len(self.update), di_database=2 - len(self.update),
                                           byte_database=0)])
        return _Hasil(self.rows)

    async def commit(self):
        pass


def _siapkan(monkeypatch, kunci="sb_secret_x"):
    monkeypatch.setattr(gambar_storage, "ref_proyek", lambda: REF)
    monkeypatch.setattr(gambar_storage.settings, "SUPABASE_SECRET_KEY", kunci)


def test_path_is_content_addressed():
    assert gambar_storage.jalur("freesia", "ab12", "image/jpeg") == "freesia/ab12.jpg"
    assert gambar_storage.jalur("freesia", "ab12", "image/x-unknown") == "freesia/ab12.img"


def test_public_url_needs_no_key(monkeypatch):
    _siapkan(monkeypatch, kunci="")
    assert not gambar_storage.aktif()
    assert gambar_storage.url_publik("freesia/ab12.jpg") == \
        f"https://{REF}.supabase.co/storage/v1/object/public/katalog/freesia/ab12.jpg"


def test_failed_upload_keeps_bytes(monkeypatch):
    _siapkan(monkeypatch)
    rows = [SimpleNamespace(id=1, slug="a", sha="s1", content_type="image/jpeg", bytes=b"x"),
            SimpleNamespace(id=2, slug="b", sha="s2", content_type="image/png", bytes=b"y")]

    async def unggah(http, path, data, ct):
        if path.startswith("b/"):
            raise gambar_storage.GagalStorage("HTTP 500")

    monkeypatch.setattr(gambar_storage, "unggah", unggah)
    db = _Db(rows)
    hasil = asyncio.run(gambar_storage.pindahkan(db, 10))
    assert db.update == [1]
    assert hasil["dipindah"] == 1 and hasil["gagal"] == [2]
    assert hasil["contoh"]["url"].endswith("/katalog/a/s1.jpg")


def test_mover_refuses_without_key(monkeypatch):
    _siapkan(monkeypatch, kunci="")
    db = _Db([SimpleNamespace(id=1, slug="a", sha="s1", content_type="image/jpeg", bytes=b"x")])
    assert asyncio.run(gambar_storage.pindahkan(db, 10))["dipindah"] == 0
    assert db.update == []


def test_moved_image_redirects(monkeypatch):
    _siapkan(monkeypatch)
    db = _Db([SimpleNamespace(bytes=None, content_type="image/jpeg", storage_path="a/s1.jpg")])
    r = asyncio.run(catalog.gambar(7, db=db))
    assert r.status_code == 301
    assert r.headers["location"].endswith("/object/public/katalog/a/s1.jpg")
    assert "immutable" in r.headers["cache-control"]


def test_unmoved_image_still_served_from_db(monkeypatch):
    _siapkan(monkeypatch)
    db = _Db([SimpleNamespace(bytes=b"jpg", content_type="image/jpeg", storage_path=None)])
    r = asyncio.run(catalog.gambar(7, db=db))
    assert r.status_code == 200 and r.body == b"jpg"
