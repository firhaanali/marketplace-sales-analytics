from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from services.kapabilitas_api import (  # noqa: E402
    KANDIDAT_BELUM_TERVERIFIKASI,
    KONTROL_PER_MARKETPLACE,
    LABEL_KANDIDAT,
    PEMBANDING_PER_MARKETPLACE,
    _probe_single_get,
    bersihkan_galat,
    is_forbidden_path,
    klasifikasi,
    pindai,
)


def test_klasifikasi_hidup():
    assert klasifikasi(ok=True, http_status=200) == "HIDUP"


def test_klasifikasi_tidak_ada_matches_control_or_404():
    assert klasifikasi(ok=False, http_status=404, pesan="HTTP 404 GET /api/v2/product/fake") == "TIDAK_ADA"
    assert (
        klasifikasi(
            ok=False,
            http_status=None,
            api_code="36009004",
            pesan="TikTok API error: code=36009004 message=Invalid path",
            kontrol=(None, "36009004"),
        )
        == "TIDAK_ADA"
    )


def test_klasifikasi_izin_ditolak():
    assert klasifikasi(ok=False, http_status=403, kontrol=(404, "")) == "IZIN_DITOLAK"
    assert (
        klasifikasi(
            ok=False,
            http_status=None,
            api_code="error_permission",
            pesan="No permission to call this API",
            kontrol=(404, ""),
        )
        == "IZIN_DITOLAK"
    )
    assert (
        klasifikasi(
            ok=False,
            http_status=None,
            api_code="105001",
            pesan="insufficient scope",
            kontrol=(404, ""),
        )
        == "IZIN_DITOLAK"
    )


def test_klasifikasi_endpoint_ada_param_kurang():
    assert klasifikasi(ok=False, http_status=405, kontrol=(404, "")) == "ENDPOINT_ADA_PARAM_KURANG"
    assert (
        klasifikasi(
            ok=False,
            http_status=None,
            api_code="error_param",
            pesan="category_id is required",
            kontrol=(404, ""),
        )
        == "ENDPOINT_ADA_PARAM_KURANG"
    )


def test_klasifikasi_lainnya():
    assert klasifikasi(ok=False, http_status=503, pesan="Service unavailable", kontrol=(404, "")) == "LAINNYA"
    assert klasifikasi(ok=False, http_status=429, pesan="Too many requests", kontrol=(404, "")) == "LAINNYA"


def test_bersihkan_galat_strips_access_token_sign_and_url():
    dirty_url = (
        "https://partner.shopeemobile.com/api/v2/sellerchat/get_conversation_list"
        "?partner_id=2001&access_token=RAHASIA_TOKEN_999&sign=DEAD1234BEEF&shop_id=777"
    )
    req = httpx.Request("GET", dirty_url)
    resp = httpx.Response(403, request=req)
    exc = httpx.HTTPStatusError(
        f"Client error '403 Forbidden' for url '{dirty_url}'",
        request=req,
        response=resp,
    )

    cleaned = bersihkan_galat(exc, "/api/v2/sellerchat/get_conversation_list?access_token=BOCOR")
    assert "access_token" not in cleaned
    assert "RAHASIA_TOKEN_999" not in cleaned
    assert "BOCOR" not in cleaned
    assert "sign=" not in cleaned
    assert "DEAD1234BEEF" not in cleaned
    assert "https://" not in cleaned
    assert "?" not in cleaned
    assert "HTTPStatusError" in cleaned
    assert "HTTP 403" in cleaned
    assert "/api/v2/sellerchat/get_conversation_list" in cleaned


def test_forbidden_paths_rejected_and_none_configured():
    all_configured = [p for _, p in KANDIDAT_BELUM_TERVERIFIKASI]
    all_configured.extend(KONTROL_PER_MARKETPLACE.values())
    for paths in PEMBANDING_PER_MARKETPLACE.values():
        all_configured.extend(paths)

    assert all(not is_forbidden_path(p) for p in all_configured)
    for bad in (
        "/api/v2/voucher/end_voucher",
        "/api/v2/product/delete_item",
        "/api/v2/order/cancel_order",
        "/api/v2/logistics/ship_order",
        "/promotion/202309/activities/remove_products",
    ):
        assert is_forbidden_path(bad)

    class DummyClient:
        called = False

        async def _get(self, path: str, extra: dict):
            self.called = True
            return {}

    dummy = DummyClient()
    with pytest.raises(ValueError):
        asyncio.run(_probe_single_get(dummy, "/api/v2/product/delete_size_chart"))
    assert dummy.called is False


def test_probe_only_calls_get_with_empty_dict_and_lazada_skipped():
    calls: list[tuple[str, dict]] = []

    class DummyClient:
        async def _get(self, path: str, extra: dict):
            calls.append((path, extra))
            return {"response": {"items": []}}

    res = asyncio.run(_probe_single_get(DummyClient(), "/api/v2/ads/get_total_balance"))
    assert calls == [("/api/v2/ads/get_total_balance", {})]
    assert res["ok"] is True
    assert LABEL_KANDIDAT == "kandidat_belum_terverifikasi"

    lazada_res = asyncio.run(pindai(None, "lazada"))
    assert lazada_res["status"] == "dilewati"
    assert lazada_res["marketplace"] == "lazada"
