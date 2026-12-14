from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from api.lazada_oauth import _status_koneksi

_NOW = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)


def _token(**kw):
    base = dict(shop_id="1", shop_name="Toko", created_at=_NOW, updated_at=_NOW, last_synced_at=None,
                expires_at=_NOW + timedelta(days=7), refresh_expires_at=_NOW + timedelta(days=30), refresh_token="r")
    return SimpleNamespace(**{**base, **kw})


def test_status_uses_the_shared_connection_fields():
    s = _status_koneksi(_token(), _NOW)
    assert s["token_expires"].startswith("2026-12-19")
    assert s["token_expired"] is False and s["can_refresh"] is True


def test_expired_token_shows_reconnect_when_refresh_also_expired():
    s = _status_koneksi(_token(expires_at=_NOW - timedelta(days=6), refresh_expires_at=_NOW - timedelta(days=1)), _NOW)
    assert s["token_expired"] is True and s["can_refresh"] is False
