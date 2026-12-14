import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.aksi_harga_tiktok import evaluasi_harga  # noqa: E402

FEE = 0.33


def _ok(baru, listing=200_000, hpp=80_000, usul=None):
    return evaluasi_harga(baru, listing, hpp, fee_rate=FEE, harga_listing_usul=usul)


def test_harga_aman_lolos():
    # lantai = 80000 / (1 - .33 - .10) = 140.350 → 150.000 lolos, turun 25%
    assert _ok(150_000) == (True, "")


def test_di_bawah_lantai_margin_ditolak():
    ok, alasan = _ok(140_000)
    assert not ok and "lantai margin" in alasan


def test_harga_di_atas_hpp_tapi_rugi_setelah_fee_ditolak():
    # kasus nyata di CLAUDE.md/state: HPP 110rb, harga 136rb rugi setelah fee
    ok, _ = evaluasi_harga(136_000, 150_000, 110_000, fee_rate=FEE)
    assert not ok


@pytest.mark.parametrize("baru", [200_000, 250_000])
def test_menaikkan_atau_sama_ditolak(baru):
    ok, alasan = _ok(baru)
    assert not ok and "hanya menurunkan" in alasan


def test_turun_lebih_dari_batas_ditolak():
    ok, alasan = evaluasi_harga(120_000, 200_000, 20_000, fee_rate=FEE)
    assert not ok and "melebihi batas" in alasan


def test_hpp_kosong_ditolak():
    assert _ok(150_000, hpp=None)[0] is False
    assert _ok(150_000, hpp=0)[0] is False


def test_listing_tak_terbaca_ditolak():
    assert evaluasi_harga(150_000, None, 80_000, fee_rate=FEE)[0] is False


def test_data_basi_ditolak():
    ok, alasan = _ok(150_000, listing=200_000, usul=180_000)
    assert not ok and "basi" in alasan
    assert _ok(150_000, listing=200_000, usul=198_000)[0] is True


def test_harga_nol_atau_negatif_ditolak():
    assert _ok(0)[0] is False
    assert _ok(-5)[0] is False


def test_eksekutor_menolak_payload_tanpa_id_tersemat():
    import asyncio
    from services.aksi_harga_tiktok import eksekutor_harga_tiktok

    usulan = {"id": 1, "shop_id": "s1", "payload": {"seller_sku": "A", "harga_baru": 100}}
    with pytest.raises(RuntimeError, match="tanpa tiktok_sku_id"):
        asyncio.run(eksekutor_harga_tiktok(None, usulan))
