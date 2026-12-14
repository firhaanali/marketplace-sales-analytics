import json
from types import SimpleNamespace

from services import kreator_kandidat as kk


def test_baris_mengubah_basis_poin_dan_membuang_tanpa_username():
    r = kk.baris({"username": "a", "nickname": "A", "avatar": {"url": "u"}, "follower_count": 32000,
                  "creator_profile": {"creator_level": 7}, "kategori": ["Muslim Fashion"],
                  "top_follower_demographics": {"major_gender": {"gender": "female", "percentage": 4884},
                                                "age_ranges": ["25-34"]},
                  "gmv": {"amount": "55165", "currency": "USD"}, "live_gmv": {"amount": "54868"}})
    assert r["gender"] == "FEMALE" and r["gender_pct"] == 48.84
    assert json.loads(r["kategori"]) == ["Muslim Fashion"] and r["gmv"] == 55165.0 and r["gmv_live"] == 54868.0
    assert kk.baris({"nickname": "tanpa username"}) is None


def _k(**kw):
    base = dict(gender_pct=75, usia=["AGE_RANGE_25_34"], gmv=1000, gmv_live=0, avg_live_uv=0, follower_count=50000)
    return SimpleNamespace(**{**base, **kw})


def test_skor_usia_cocok_dan_konsisten_lebih_tinggi():
    cocok, alasan = kk._skor(_k(), 1.0, 1000, 500)
    lain, _ = kk._skor(_k(usia=["AGE_RANGE_18_24"]), 0.75, 1000, 500)
    assert cocok > lain and alasan == ["Usia pengikut 25–44", "GMV konsisten"]


def test_skor_penjual_live_mengalahkan_penjual_video_dengan_gmv_sama():
    live, alasan = kk._skor(_k(gmv_live=900, avg_live_uv=300), None, 1000, 500)
    video, _ = kk._skor(_k(gmv_live=0), None, 1000, 500)
    assert live > video and "Jualan lewat LIVE" in alasan


def test_galat_selain_dibatasi_memulai_ulang_putaran(monkeypatch):
    import asyncio
    from services import tiktok_affiliate

    async def cari(*_a, **_k):
        return {"status": "request_tidak_valid"}
    monkeypatch.setattr(tiktok_affiliate, "cari", cari)
    monkeypatch.setattr(kk, "STATUS", {**kk.STATUS, "putaran_mulai": "x", "halaman": 7, "token": "mati", "search_key": "s"})
    asyncio.run(kk.satu_halaman(None))
    assert kk.STATUS["token"] == "" and kk.STATUS["putaran_mulai"] is None and kk.STATUS["halaman"] == 0
