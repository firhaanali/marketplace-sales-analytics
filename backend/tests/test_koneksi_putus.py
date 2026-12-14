from datetime import datetime, timezone
from types import SimpleNamespace

from services.token_refresh import teks_koneksi_putus


def test_teks_koneksi_putus_names_shop_and_wib_time():
    rows = [SimpleNamespace(marketplace="lazada", shop_id="100000002", shop_name="ID00SAMPLE",
                            expires_at=datetime(2026, 12, 6, 16, 5, tzinfo=timezone.utc))]
    teks = teks_koneksi_putus(rows)
    assert "Lazada ID00SAMPLE, terputus sejak 6 Des 2026 pukul 23.05 WIB" in teks
    assert "Koneksi API" in teks


def test_teks_koneksi_putus_falls_back_to_shop_id():
    rows = [SimpleNamespace(marketplace="shopee_ams", shop_id="123", shop_name=None,
                            expires_at=datetime(2026, 12, 1, tzinfo=timezone.utc))]
    assert "• Shopee Affiliate 123," in teks_koneksi_putus(rows)


def test_refresh_failure_reported_only_when_close_to_lapsing():
    from datetime import timedelta

    from services.token_refresh import gagal_mepet, teks_refresh_gagal
    now = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)
    jauh = {"marketplace": "lazada", "shop": "ID67", "expires_at": now + timedelta(hours=20)}
    dekat = {"marketplace": "lazada", "shop": "ID67", "expires_at": now + timedelta(hours=5)}
    assert gagal_mepet([jauh], now) == []
    assert gagal_mepet([jauh, dekat], now) == [dekat]
    assert "Lazada ID67, token habis 19 Des pukul 12.00 WIB" in teks_refresh_gagal([dekat])


def test_teks_segera_putus_names_deadline_in_wib():
    from services.token_refresh import teks_segera_putus
    rows = [SimpleNamespace(marketplace="lazada", shop_id="4006", shop_name="ID00SAMPLE",
                            refresh_expires_at=datetime(2027, 1, 11, 11, 30, tzinfo=timezone.utc))]
    teks = teks_segera_putus(rows)
    assert "Lazada ID00SAMPLE, izin habis 11 Jan 2027 pukul 18.30 WIB" in teks
    assert "Koneksi API" in teks
