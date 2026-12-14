"""Results cached until a source table is written (Supabase egress, 14 Dec 2026)."""
import asyncio

from services import cache_tabel


class _Hasil:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _DB:
    """pg_stat_user_tables stand-in: `tulis()` bumps the update counter of a table."""
    def __init__(self):
        self.upd = {"a": 0, "b": 0}

    def tulis(self, t):
        self.upd[t] += 1

    async def execute(self, _q, p):
        return _Hasil([(t, 0, self.upd[t], 0) for t in sorted(p["t"])])


def test_cached_until_a_source_table_changes():
    cache_tabel.lupakan()
    db, n = _DB(), {"muat": 0}

    async def muat():
        n["muat"] += 1
        return {"x": [n["muat"]]}

    async def ambil(segar=False):
        return await cache_tabel.ambil(db, "k", ("a", "b"), muat, segar=segar)

    async def jalan():
        a1 = await ambil()
        a2 = await ambil()
        assert a1 == a2 == {"x": [1]} and n["muat"] == 1
        a2["x"].append(99)                       # a caller mutating its copy does not touch the cache
        assert (await ambil()) == {"x": [1]}
        db.tulis("b")
        assert (await ambil()) == {"x": [2]} and n["muat"] == 2
        assert (await ambil(segar=True)) == {"x": [3]}   # write paths always read fresh
        assert (await ambil()) == {"x": [3]} and n["muat"] == 3

    asyncio.run(jalan())


def test_expires_after_max_age(monkeypatch):
    cache_tabel.lupakan()
    db, n = _DB(), {"muat": 0}

    async def muat():
        n["muat"] += 1
        return n["muat"]

    jam = {"t": 1000.0}
    monkeypatch.setattr(cache_tabel.time, "monotonic", lambda: jam["t"])

    async def jalan():
        assert await cache_tabel.ambil(db, "k", ("a",), muat) == 1
        jam["t"] += cache_tabel.UMUR_MAKS_S - 1
        assert await cache_tabel.ambil(db, "k", ("a",), muat) == 1
        jam["t"] += 2
        assert await cache_tabel.ambil(db, "k", ("a",), muat) == 2

    asyncio.run(jalan())
