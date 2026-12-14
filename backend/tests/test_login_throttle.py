from services import login_throttle as lt


def setup_function():
    lt._gagal.clear()
    lt._jumlah.update(i=0, akun=0)


def test_blokir_pasangan_username_ip_setelah_batas():
    for i in range(lt.MAX_PER_PAIR):
        assert lt.mulai_percobaan("Budi", "1.1.1.1", now=i) == 0
    assert lt.mulai_percobaan("budi", "1.1.1.1", now=20) > 0


def test_ip_lain_tidak_ikut_terkunci_untuk_username_sama():
    for i in range(lt.MAX_PER_PAIR):
        lt.mulai_percobaan("budi", "1.1.1.1", now=i)
    assert lt.mulai_percobaan("budi", "9.9.9.9", now=20) == 0


def test_ganti_ip_tetap_tertahan_batas_username_global():
    for i in range(lt.MAX_PER_USERNAME):
        assert lt.mulai_percobaan("budi", f"10.0.{i // 250}.{i % 250}", now=i) == 0
    assert lt.mulai_percobaan("budi", "8.8.8.8", now=200) > 0


def test_blokir_per_ip_lintas_username():
    for i in range(lt.MAX_PER_IP):
        lt.mulai_percobaan(f"user{i}", "4.4.4.4", now=i)
    assert lt.mulai_percobaan("orang_baru", "4.4.4.4", now=40) > 0


def test_jendela_lewat_membuka_blokir():
    for i in range(lt.MAX_PER_PAIR):
        lt.mulai_percobaan("budi", "1.1.1.1", now=i)
    assert lt.mulai_percobaan("budi", "1.1.1.1", now=lt.WINDOW_S + 100) == 0


def test_login_berhasil_mereset_pasangan_dan_username():
    for i in range(lt.MAX_PER_PAIR - 1):
        lt.mulai_percobaan("budi", "1.1.1.1", now=i)
    lt.mulai_percobaan("budi", "1.1.1.1", now=20)
    lt.login_berhasil("budi", "1.1.1.1")
    assert lt.mulai_percobaan("budi", "1.1.1.1", now=21) == 0
    assert "p:budi|1.1.1.1" in lt._gagal and len(lt._gagal["p:budi|1.1.1.1"]) == 1


def test_ipv6_dikelompokkan_per_64():
    assert lt._normalisasi("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == lt._normalisasi("2001:db8:1:2::1")
    assert lt._normalisasi("2001:db8:1:3::1") != lt._normalisasi("2001:db8:1:2::1")
    assert lt._normalisasi("203.0.113.9") == "203.0.113.9"


def test_ipv4_mapped_dikembalikan_ke_ipv4_bukan_satu_kunci_bersama():
    assert lt._normalisasi("::ffff:203.0.113.9") == "203.0.113.9"
    assert lt._normalisasi("::ffff:203.0.113.10") != lt._normalisasi("::ffff:203.0.113.9")


def test_banjir_ipv6_satu_blok_tetap_kena_batas_ip():
    for i in range(lt.MAX_PER_IP):
        lt.mulai_percobaan(f"u{i}", lt._normalisasi(f"2001:db8:1:2::{i + 1}"), now=i)
    assert lt.mulai_percobaan("lain", lt._normalisasi("2001:db8:1:2::ffff"), now=40) > 0


def test_kelas_akun_penuh_tidak_mengunci_semua_dan_counter_aktif_utuh(monkeypatch):
    monkeypatch.setattr(lt, "MAX_KEYS_AKUN", 6)
    lt.mulai_percobaan("pemilik", "1.1.1.1", now=0)
    aktif = {k for k in lt._gagal if not k.startswith("i:")}
    for i in range(10):
        assert lt.mulai_percobaan(f"x{i}", f"5.5.5.{i}", now=1 + i) == 0
    assert lt._jumlah["akun"] <= 6
    assert aktif <= set(lt._gagal)
    assert lt.mulai_percobaan("orang_baru", "7.7.7.7", now=50) == 0
    assert "i:7.7.7.7" in lt._gagal


def test_kelas_penuh_pulih_setelah_jendela_lewat(monkeypatch):
    monkeypatch.setattr(lt, "MAX_KEYS_AKUN", 4)
    for i in range(5):
        lt.mulai_percobaan(f"x{i}", f"5.5.5.{i}", now=i)
    lt.mulai_percobaan("baru", "8.8.8.8", now=lt.WINDOW_S + 100)
    assert "p:baru|8.8.8.8" in lt._gagal
