import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.aksi_harga_shopee import (  # noqa: E402
    bulatkan_naik, eksekutor_harga_shopee, evaluasi_kenaikan, harga_target)

RASIO = 0.73


@pytest.mark.parametrize("x,harapan", [(158_730, 158_900), (158_900, 158_900), (158_901, 159_900),
                                       (100, 900), (126_984, 127_900)])
def test_bulatkan_naik(x, harapan):
    assert bulatkan_naik(x) == harapan
    assert bulatkan_naik(x) >= x


def test_harga_target_camelia_dan_kasus_tak_terdefinisi():
    assert harga_target(100_000, RASIO) == 158_900          # HPP/(0,73-0,10)=158.730
    assert harga_target(100_000, 0.10) is None
    assert harga_target(0, RASIO) is None


def test_kenaikan_aman_lolos():
    assert evaluasi_kenaikan(158_900, 108_900, 100_000, RASIO) == (True, "")


@pytest.mark.parametrize("baru,listing", [(108_900, 108_900), (100_000, 108_900)])
def test_turun_atau_sama_ditolak(baru, listing):
    ok, alasan = evaluasi_kenaikan(baru, listing, 100_000, RASIO)
    assert not ok and "hanya menaikkan" in alasan


def test_naik_melebihi_batas_ditolak():
    ok, alasan = evaluasi_kenaikan(180_000, 100_000, 90_000, RASIO)
    assert not ok and "melebihi batas" in alasan


def test_masih_di_bawah_impas_ditolak():
    # 120.000 × 0,73 = 87.600 < HPP 100.000
    ok, alasan = evaluasi_kenaikan(120_000, 108_900, 100_000, RASIO)
    assert not ok and "belum menutup HPP" in alasan


def test_hpp_atau_rasio_kosong_ditolak():
    assert evaluasi_kenaikan(158_900, 108_900, None, RASIO)[0] is False
    assert evaluasi_kenaikan(158_900, 108_900, 100_000, None)[0] is False


def test_data_basi_ditolak():
    ok, alasan = evaluasi_kenaikan(158_900, 120_000, 100_000, RASIO, harga_listing_usul=108_900)
    assert not ok and "basi" in alasan
    assert evaluasi_kenaikan(158_900, 109_500, 100_000, RASIO, harga_listing_usul=108_900)[0] is True


def test_eksekutor_menolak_payload_tanpa_item():
    with pytest.raises(RuntimeError, match="usulan tidak sah"):
        asyncio.run(eksekutor_harga_shopee(None, {"id": 1, "shop_id": "s", "payload": {"models": []}}))
