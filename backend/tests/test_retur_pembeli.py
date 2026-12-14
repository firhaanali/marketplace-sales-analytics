from datetime import datetime, timedelta, timezone

from services.stok_gudang import BarisPesanan, ReturPembeli, rangkum_pesanan

SKRG = datetime(2026, 11, 6, tzinfo=timezone.utc)


def _baris(order, sku, bucket="selesai", qty=1):
    return BarisPesanan(marketplace="tiktok", order_id=order, sku=sku, qty=qty, bucket=bucket,
                        waktu=SKRG - timedelta(days=10), keluar=SKRG - timedelta(days=8), batal=None)


def test_retur_pembeli_masuk_daftar_retur_meski_pesanan_selesai():
    rp = {("tiktok", "A"): ReturPembeli(dibuat=SKRG - timedelta(days=2), resi="JX1", sku=frozenset({"aster-pink"}))}
    _, retur = rangkum_pesanan([_baris("A", "aster-pink")], {}, SKRG, set(), rp)
    assert len(retur) == 1
    assert retur[0].sumber == "pembeli" and retur[0].resi_retur == "JX1"


def test_hanya_sku_yang_diretur_masuk():
    rp = {("tiktok", "A"): ReturPembeli(dibuat=SKRG, resi="JX1", sku=frozenset({"a-1"}))}
    _, retur = rangkum_pesanan([_baris("A", "a-1"), _baris("A", "b-2")], {}, SKRG, set(), rp)
    assert [r.sku for r in retur] == ["a-1"]


def test_sudah_diterima_tidak_muncul_lagi():
    rp = {("tiktok", "A"): ReturPembeli(dibuat=SKRG, resi="JX1", sku=None)}
    _, retur = rangkum_pesanan([_baris("A", "a-1")], {}, SKRG, {("tiktok:A", "a-1")}, rp)
    assert retur == []


def test_tanpa_retur_pembeli_perilaku_lama_tidak_berubah():
    _, retur = rangkum_pesanan([_baris("A", "a-1")], {}, SKRG, set())
    assert retur == []
    _, retur = rangkum_pesanan([_baris("B", "a-1", bucket="dibatalkan")], {}, SKRG, set())
    assert len(retur) == 1 and retur[0].sumber == ""


def test_batal_dan_retur_pembeli_tidak_dobel():
    rp = {("tiktok", "A"): ReturPembeli(dibuat=SKRG, resi="JX1", sku=None)}
    _, retur = rangkum_pesanan([_baris("A", "a-1", bucket="dibatalkan")], {}, SKRG, set(), rp)
    assert len(retur) == 1
