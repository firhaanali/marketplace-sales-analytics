from datetime import date, datetime
from zoneinfo import ZoneInfo

from services.expense_recurring import bulan_wib, tanggal_potong


def test_tanggal_potong_kosong():
    assert tanggal_potong(2026, 11, None) is None
    assert tanggal_potong(2026, 11, 0) is None


def test_tanggal_potong_dipotong_ke_akhir_bulan():
    assert tanggal_potong(2026, 2, 31) == date(2026, 2, 28)
    assert tanggal_potong(2028, 2, 31) == date(2028, 2, 29)
    assert tanggal_potong(2026, 11, 5) == date(2026, 11, 5)


def test_bulan_wib_memakai_zona_jakarta():
    # 31 Okt 20:00 UTC = 1 Nov 03:00 WIB → sudah bulan November
    utc = datetime(2026, 10, 31, 20, 0, tzinfo=ZoneInfo("UTC"))
    assert bulan_wib(utc.astimezone(ZoneInfo("Asia/Jakarta"))) == "2026-11"
