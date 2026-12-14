import asyncio

from services.harga_pantau import bandingkan, reguler_tiktok


def _g(stok=10, normal=300000, eff_min=300000, eff_max=None, hpp=60000):
    return {"stok": stok, "normal": normal, "eff_min": eff_min, "eff_max": eff_max or eff_min, "hpp": hpp}


def test_lazada_tanpa_diskon_jauh_di_atas_tiktok_terdeteksi():
    r = bandingkan({"luna": _g()}, {"luna": 129900}, batas=0.10)
    assert r[0]["produk"] == "luna" and "lazada_lebih_mahal" in r[0]["temuan"] and r[0]["tanpa_diskon"]


def test_harga_sama_dengan_tiktok_tidak_ada_temuan():
    assert bandingkan({"luna": _g(eff_min=129900)}, {"luna": 129900}, batas=0.10) == []


def test_stok_nol_diabaikan():
    assert bandingkan({"luna": _g(stok=0)}, {"luna": 129900}, batas=0.10) == []


def test_di_bawah_impas_memakai_biaya_lazada(monkeypatch):
    from config.settings import settings
    monkeypatch.setattr(settings, "PANTAU_HARGA_ABAIKAN", "")
    # 87.500 × 0,83 = 72.625 < HPP 75.000
    r = bandingkan({"kenanga": _g(normal=175000, eff_min=87500, hpp=75000)}, {"kenanga": 87500}, batas=0.10)
    assert r and "di_bawah_impas" in r[0]["temuan"]
    # 99.900 × 0,83 = 82.917 > 75.000 → aman
    assert bandingkan({"kenanga": _g(normal=175000, eff_min=99900, hpp=75000)}, {"kenanga": 99900}, batas=0.10) == []


def test_lazada_lebih_murah_dari_tiktok():
    r = bandingkan({"x": _g(normal=200000, eff_min=60000, hpp=30000)}, {"x": 100000}, batas=0.10)
    assert "lazada_lebih_murah" in r[0]["temuan"]


def test_urut_stok_terbesar_dulu():
    r = bandingkan({"a": _g(stok=5), "b": _g(stok=50)}, {"a": 100000, "b": 100000}, batas=0.10)
    assert [x["produk"] for x in r] == ["b", "a"]


def test_reguler_tiktok_pakai_diskon_tetap_bukan_flash():
    p = {"harga_dasar": 300000, "lapisan": [
        {"jenis": "diskon_tetap", "status": "aktif", "harga_min": 174900},
        {"jenis": "flash", "status": "aktif", "harga_min": 109900}]}
    assert reguler_tiktok(p) == 174900
    assert reguler_tiktok({"harga_dasar": 300000, "lapisan": []}) == 300000


def test_llm_tanpa_kunci_mengembalikan_none(monkeypatch):
    from config.settings import settings
    from services import llm
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    assert asyncio.run(llm.ringkas("s", "f")) is None


def test_llm_memanggil_openrouter_dengan_model_dari_env(monkeypatch):
    from config.settings import settings
    from services import llm
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "kunci-uji")
    monkeypatch.setattr(settings, "OPENROUTER_MODEL", "deepseek/model-uji")
    lihat = {}

    class Resp:
        is_success = True
        def json(self): return {"choices": [{"message": {"content": "  ringkasan  "}}]}

    class Klien:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, url, headers=None, json=None):
            lihat.update(url=url, headers=headers, json=json)
            return Resp()

    monkeypatch.setattr(llm.httpx, "AsyncClient", Klien)
    assert asyncio.run(llm.ringkas("sistem", "fakta")) == "ringkasan"
    assert lihat["url"].startswith("https://openrouter.ai/")
    assert lihat["json"]["model"] == "deepseek/model-uji"
    assert lihat["headers"]["Authorization"] == "Bearer kunci-uji"


def test_llm_galat_jaringan_tidak_melempar(monkeypatch):
    from config.settings import settings
    from services import llm
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "k")

    class Klien:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def post(self, *a, **k): raise RuntimeError("putus")

    monkeypatch.setattr(llm.httpx, "AsyncClient", Klien)
    assert asyncio.run(llm.ringkas("s", "f")) is None


def test_produk_yang_sengaja_berbeda_diabaikan(monkeypatch):
    from config.settings import settings
    monkeypatch.setattr(settings, "PANTAU_HARGA_ABAIKAN", "jasmin, kenanga")
    g = _g(normal=200000, eff_min=87900, hpp=80000)
    assert bandingkan({"jasmin": g}, {"jasmin": 87900}, batas=0.10) == []        # di bawah impas tapi disengaja
    assert bandingkan({"audi": g}, {"audi": 87900}, batas=0.10)
