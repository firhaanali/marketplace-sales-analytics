from services.kunjungan import normalisasi_path


def test_normalisasi_membuang_query_hash_dan_garis_miring_akhir():
    assert normalisasi_path("/Harga-Jual/?bulan=2026-10#x") == "/harga-jual"
    assert normalisasi_path("/") == "/"


def test_normalisasi_menolak_yang_tidak_wajar():
    assert normalisasi_path("") is None
    assert normalisasi_path(None) is None
    assert normalisasi_path("harga-jual") is None
    assert normalisasi_path("/a b") is None
    assert normalisasi_path("/" + "a" * 200) is None
    assert normalisasi_path("/<script>") is None
