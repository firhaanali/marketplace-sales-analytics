"""
Area kerja (bisnis / operasional) — services/area_akses.py.

Yang dikunci: user Omnichannel saja TIDAK bisa membuka API laba/keuangan/HPP
walau memanggilnya langsung, tetapi semua API halaman Omnichannel tetap
terbuka; endpoint yang tidak terdaftar tertutup untuknya (deny by default).
"""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.area_akses import akses_user, area_path, boleh  # noqa: E402

OPS = SimpleNamespace(role="staff", akses=["operasional"])
BIS = SimpleNamespace(role="viewer", akses=["bisnis"])
SA = SimpleNamespace(role="superadmin", akses=["operasional"])
LAMA = SimpleNamespace(role="staff", akses=None)


@pytest.mark.parametrize("path", [
    "/report/pesanan", "/report/penjualan-hari-ini", "/report/sinkron-stok/produk", "/report/sinkron-stok/rencana",
    "/report/sinkron-stok/pratinjau", "/report/restock", "/report/inventory-status",
    "/report/retur-bukti", "/report/fake-orders", "/report/fake-orders/summary",
    "/cod-risk/summary", "/api/tiktok/resi/siap-cetak", "/api/tiktok/resi/ambil",
    "/master/fake-accounts", "/master/sku-alias", "/master/sku-alias/suggestions",
    "/api/tiktok/retur/sync", "/report/stok-gudang/produk", "/report/stok-gudang/mutasi",
    "/report/stok-gudang/retur/terima", "/report/stok-gudang/kirim/pratinjau",
    "/report/stok-gudang/kirim",
])
def test_omnichannel_boleh_halamannya(path):
    assert boleh(OPS, path)


@pytest.mark.parametrize("path", [
    "/report/profit/summary", "/report/profit", "/analysis/business-summary",
    "/expenses/logs", "/master/hpp", "/report/laporan-keuangan",
    "/report/endpoint-baru-yang-lupa-didaftarkan",
])
def test_omnichannel_ditolak_bisnis(path):
    assert not boleh(OPS, path)


@pytest.mark.parametrize("path", ["/auth/me", "/report/sync-overview",
                                  "/promotions/expiring", "/report/cakupan-marketplace"])
def test_umum_untuk_semua(path):
    assert boleh(OPS, path) and boleh(BIS, path)
    assert area_path(path) is None


def test_bisnis_saja_tidak_buka_omnichannel():
    assert boleh(BIS, "/report/profit/summary")
    assert not boleh(BIS, "/report/pesanan")


def test_awalan_tidak_bocor():
    # "/report/pesanan" tidak boleh membuka "/report/pesananX"
    assert area_path("/report/pesananX") == "bisnis"


def test_superadmin_dan_data_lama_punya_semua():
    assert akses_user(SA) == {"bisnis", "operasional"}
    assert akses_user(LAMA) == {"bisnis", "operasional"}
