import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from api import shopee_write


@pytest.mark.parametrize("readback,audit_fails,expected", [
    ({"voucher_code": "TEST", "item_id_list": [2, 1]}, False, "ok"),
    ({"voucher_code": "TKCOTEST", "item_id_list": [1, 2]}, False, "ok"),   # awalan toko dari Shopee
    ({"voucher_code": "TEST", "item_id_list": [1]}, False, "perlu_pemeriksaan"),
    (RuntimeError("read failed"), False, "perlu_pemeriksaan"),
    ({"voucher_code": "TEST", "item_id_list": [1, 2]}, True, "perlu_pemeriksaan"),
])
def test_creation_preserves_id_and_reports_verification(monkeypatch, readback, audit_fails, expected):
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    client.add_voucher = AsyncMock(return_value=123)
    client.get_voucher = AsyncMock(side_effect=readback) if isinstance(readback, Exception) else AsyncMock(return_value=readback)
    monkeypatch.setattr(shopee_write.ShopeeClient, "from_db", AsyncMock(return_value=client))
    audit = AsyncMock(side_effect=RuntimeError("audit failed") if audit_fails else None)
    monkeypatch.setattr(shopee_write, "log_action", audit)
    monkeypatch.setattr(shopee_write, "get_client_ip", lambda request: "127.0.0.1")
    db = MagicMock(commit=AsyncMock(), rollback=AsyncMock())
    token = "test-token-123456789"
    monkeypatch.setattr(shopee_write, "_pending_ulang", {token: {
        "shop_id": "shop", "dari": 1,
        "payload": {"voucher_code": "TEST", "item_id_list": [1, 2]},
        "expires": datetime.now(timezone.utc) + timedelta(minutes=5),
    }})

    result = asyncio.run(shopee_write.eksekusi_voucher_ulang(
        shopee_write.VoucherUlangEksekusiIn(shop_id="shop", confirmation_token=token),
        request=MagicMock(), db=db, user=MagicMock(),
    ))

    assert result["voucher_id"] == 123
    assert result["status"] == expected
    audit.assert_awaited_once()
    if isinstance(readback, Exception):
        assert result["terbaca"] is None
        db.commit.assert_awaited_once()
    elif len(readback["item_id_list"]) == 1:
        assert result["field_berbeda"] == ["item_id_list"]
    if audit_fails:
        assert result["audit_error"]
        db.rollback.assert_awaited_once()
