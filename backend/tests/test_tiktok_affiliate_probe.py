import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from services import tiktok_affiliate_probe as module


@pytest.mark.parametrize("mode", ["sukses", "kosong", "dua_halaman", "izin_ditolak", "invalid", "timeout"])
def test_probe_sanitized_and_bounded(monkeypatch, mode):
    monkeypatch.setattr(module.settings, "TIKTOK_APP_KEY", "test-key")
    monkeypatch.setattr(module.settings, "TIKTOK_APP_SECRET", "test-secret")
    token = SimpleNamespace(shop_cipher="private-cipher", access_token="private-token")
    db = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = [token]
    db.execute = AsyncMock(return_value=result)
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "POST"
        assert request.content == b"{}"
        assert request.url.path in {entry[1] for entry in module.SEARCHES}
        if mode == "timeout":
            raise httpx.ReadTimeout("private-token")
        if mode == "izin_ditolak":
            return httpx.Response(403, text="private-token")
        if mode == "invalid":
            return httpx.Response(400, json={"code": 100000, "message": "private-token"})
        key = next(entry[4] for entry in module.SEARCHES if entry[1] == request.url.path)
        records = [] if mode == "kosong" else [{"id": "private-id", "username": "private-name"}]
        return httpx.Response(200, json={"code": 0, "request_id": "REQ-1", "data": {
            key: records, "next_page_token": "private-cursor" if mode == "dua_halaman" else ""}})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    output = asyncio.run(module.probe(db))
    assert len(requests) == 3
    expected = {"dua_halaman": "sukses", "invalid": "request_tidak_valid"}.get(mode, mode)
    assert all(item["status"] == expected for item in output["hasil"][:3])
    if mode in ("sukses", "kosong", "dua_halaman"):
        assert output["hasil"][0]["halaman_berikutnya"] is (mode == "dua_halaman")
    assert output["hasil"][-1]["status"] == "TIDAK DITEMUKAN"
    assert all(value not in str(output) for value in ("private-id", "private-name", "private-token", "private-cipher", "private-cursor"))
    db.commit.assert_not_called()


def test_missing_or_ambiguous_token_never_calls_api(monkeypatch):
    db = MagicMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    db.execute = AsyncMock(return_value=result)
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **kw: pytest.fail("API must not be called"))
    assert asyncio.run(module.probe(db))["status"] == "token_tidak_tunggal"
    db.commit.assert_not_called()
