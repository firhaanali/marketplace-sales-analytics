"""
Read-only GET-only marketplace API capability scanner.

Probes candidate endpoints using ONLY `client._get(path, {})` (no query params,
no request body, no POST/PUT/DELETE) alongside one fake control path and known
comparator paths so responses can be classified from real API behavior rather
than third-party blog posts.

Intentionally NOT used here:
- ShopeeClient.from_db / TikTokClient.from_db (contain auto-refresh / db.commit branches)
- LazadaClient (has no `_get(path, {})` helper, only `_request` supporting POST)
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from models.models import OAuthToken
from services.shopee_client import ShopeeClient
from services.tiktok_client import TikTokClient

LABEL_KANDIDAT = "kandidat_belum_terverifikasi"
LABEL_PEMBANDING = "pembanding"
LABEL_KONTROL = "kontrol"

KATEGORI_VALID = (
    "HIDUP",
    "ENDPOINT_ADA_PARAM_KURANG",
    "IZIN_DITOLAK",
    "TIDAK_ADA",
    "LAINNYA",
)

FORBIDDEN_PATH_TOKENS = ("end_", "delete_", "cancel_", "ship_", "remove_")

KANDIDAT_BELUM_TERVERIFIKASI: tuple[tuple[str, str], ...] = (
    ("shopee", "/api/v2/sellerchat/get_conversation_list"),
    ("shopee", "/api/v2/product/get_comment"),
    ("shopee", "/api/v2/returns/get_return_detail"),
    ("shopee", "/api/v2/ads/get_total_balance"),
    ("shopee", "/api/v2/ads/edit_manual_product_ads"),
    ("shopee", "/api/v2/ads/create_manual_product_ads"),
    ("tiktok", "/customer_service/202309/conversations"),
)

KONTROL_PER_MARKETPLACE: dict[str, str] = {
    "shopee": "/api/v2/product/tidak_ada_endpoint_kontrol_xyz",
    "tiktok": "/customer_service/202309/tidak_ada_endpoint_kontrol_xyz",
}

PEMBANDING_PER_MARKETPLACE: dict[str, tuple[str, ...]] = {
    "shopee": (
        "/api/v2/product/get_size_chart_list",
    ),
    "tiktok": (
        "/return_refund/202309/returns/search",
        "/analytics/202409/shop_skus/performance",
    ),
}

_SECRET_KV_RE = re.compile(
    r"(?i)\b(access_token|refresh_token|sign|app_secret|partner_key|shop_cipher|token)\s*=\s*[^\s&\"']+"
)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_QUERY_RE = re.compile(r"\?\S*")
_HTTP_CODE_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)
_SHOPEE_API_ERR_RE = re.compile(r"Shopee API error\s*\[[^\]]*\]:\s*([A-Za-z0-9_.-]{1,64})")
_TIKTOK_API_ERR_RE = re.compile(r"\bcode=([A-Za-z0-9_.-]{1,64})")
_SAFE_CODE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def is_forbidden_path(path: str) -> bool:
    lowered = (path or "").lower()
    return any(token in lowered for token in FORBIDDEN_PATH_TOKENS)


def _strip_urls_and_secrets(text: str) -> str:
    cleaned = _URL_RE.sub("", text or "")
    cleaned = _QUERY_RE.sub("", cleaned)
    cleaned = _SECRET_KV_RE.sub("", cleaned)
    return cleaned.strip()


def _sanitize_path(path: str) -> str:
    raw = _URL_RE.sub("", path or "")
    raw = _QUERY_RE.sub("", raw)
    raw = _SECRET_KV_RE.sub("", raw).strip()
    return raw or "/"


def ekstrak_info_galat(exc: BaseException | str) -> tuple[str, int | None, str, str]:
    err_type = type(exc).__name__ if isinstance(exc, BaseException) else "Error"
    raw = str(exc or "")

    http_status: int | None = None
    resp = getattr(exc, "response", None)
    status_attr = getattr(resp, "status_code", None)
    if isinstance(status_attr, int):
        http_status = status_attr

    cleaned = _strip_urls_and_secrets(raw)
    if http_status is None:
        m_http = _HTTP_CODE_RE.search(cleaned)
        if m_http:
            http_status = int(m_http.group(1))

    api_code = ""
    for pattern in (_SHOPEE_API_ERR_RE, _TIKTOK_API_ERR_RE):
        m_code = pattern.search(cleaned)
        if m_code:
            candidate = m_code.group(1)
            if _SAFE_CODE_RE.match(candidate) and not _SECRET_KV_RE.search(candidate):
                api_code = candidate
                break

    return err_type, http_status, api_code, cleaned


def bersihkan_galat(exc: BaseException | str, path: str) -> str:
    err_type, http_status, api_code, _ = ekstrak_info_galat(exc)
    safe_path = _sanitize_path(path)
    http_part = f"HTTP {http_status}" if http_status is not None else "HTTP -"
    code_part = f" code={api_code}" if api_code else ""
    return f"[{err_type}] {http_part}{code_part} {safe_path}"


def klasifikasi(
    *,
    ok: bool = False,
    http_status: int | None = None,
    api_code: str | int | None = None,
    pesan: str = "",
    kontrol: tuple[int | None, str] | None = None,
) -> str:
    if ok:
        return "HIDUP"

    code_norm = str(api_code or "").strip().lower()
    msg_norm = _strip_urls_and_secrets(pesan).lower()

    if kontrol is not None:
        ctrl_http, ctrl_code = kontrol[0], (kontrol[1] or "").strip().lower()
        if (ctrl_http is not None or ctrl_code) and (http_status, code_norm) == (ctrl_http, ctrl_code):
            return "TIDAK_ADA"

    if http_status == 404 or code_norm in {"error_not_found", "not_found", "404"}:
        return "TIDAK_ADA"
    if any(
        phrase in msg_norm
        for phrase in ("path not found", "route not found", "api not found", "unknown api", "invalid path")
    ):
        return "TIDAK_ADA"

    if http_status in (401, 403):
        return "IZIN_DITOLAK"
    if any(
        kw in code_norm or kw in msg_norm
        for kw in (
            "error_permission",
            "error_auth",
            "no_permission",
            "permission",
            "forbidden",
            "unauthorized",
            "access denied",
            "insufficient scope",
            "scope",
            "105001",
        )
    ):
        return "IZIN_DITOLAK"

    if http_status in (405, 422):
        return "ENDPOINT_ADA_PARAM_KURANG"
    if any(
        kw in code_norm or kw in msg_norm
        for kw in (
            "error_param",
            "invalid_param",
            "invalid parameter",
            "missing",
            "required",
            "parameter",
            "param",
            "method not allowed",
            "wrong method",
            "http method",
        )
    ):
        return "ENDPOINT_ADA_PARAM_KURANG"
    if http_status == 400 and "invalid api version" not in msg_norm:
        return "ENDPOINT_ADA_PARAM_KURANG"

    return "LAINNYA"


async def _load_active_token(db: AsyncSession, marketplace: str) -> OAuthToken | None:
    now = datetime.now(timezone.utc)
    return (
        await db.execute(
            select(OAuthToken)
            .where(
                OAuthToken.marketplace == marketplace,
                OAuthToken.is_active == True,  # noqa: E712
                OAuthToken.expires_at > now,
            )
            .order_by(OAuthToken.created_at, OAuthToken.id)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _probe_single_get(client: Any, path: str) -> dict[str, Any]:
    if is_forbidden_path(path):
        raise ValueError(f"Path terlarang untuk dipindai: {_sanitize_path(path)}")

    try:
        resp = await client._get(path, {})
        payload = resp.get("response") if isinstance(resp, dict) and "response" in resp else resp
        top_keys = sorted(payload.keys())[:10] if isinstance(payload, dict) else []
        return {
            "ok": True,
            "http_status": 200,
            "api_code": "",
            "raw_clean": "",
            "galat": None,
            "kunci_respons": top_keys,
        }
    except Exception as exc:
        _, http_status, api_code, cleaned = ekstrak_info_galat(exc)
        return {
            "ok": False,
            "http_status": http_status,
            "api_code": api_code,
            "raw_clean": cleaned,
            "galat": bersihkan_galat(exc, path),
            "kunci_respons": [],
        }


def _format_probe_item(
    path: str,
    label: str,
    raw_probe: dict[str, Any],
    kontrol_sig: tuple[int | None, str] | None,
) -> dict[str, Any]:
    kategori = klasifikasi(
        ok=raw_probe["ok"],
        http_status=raw_probe["http_status"],
        api_code=raw_probe["api_code"],
        pesan=raw_probe["raw_clean"],
        kontrol=kontrol_sig,
    )
    return {
        "path": _sanitize_path(path),
        "label": label,
        "kategori": kategori,
        "http_status": raw_probe["http_status"],
        "kode_api": raw_probe["api_code"] or None,
        "galat": raw_probe["galat"],
        "kunci_respons": raw_probe["kunci_respons"],
    }


async def pindai(db: AsyncSession, marketplace: str) -> dict[str, Any]:
    mp = (marketplace or "").strip().lower()
    if mp not in ("shopee", "tiktok", "lazada"):
        raise ValueError(f"Marketplace tidak didukung: {marketplace}")

    if mp == "lazada":
        return {
            "status": "dilewati",
            "marketplace": "lazada",
            "alasan": (
                "LazadaClient tidak memiliki helper _get(path, {}); "
                "pemindaian dilewati sesuai aturan keamanan GET-saja."
            ),
            "hasil": [],
        }

    token_row = await _load_active_token(db, mp)
    if not token_row:
        return {
            "status": "belum_terotorisasi",
            "marketplace": mp,
            "alasan": f"Tidak ada token OAuth aktif yang belum kedaluwarsa untuk {mp}.",
            "hasil": [],
        }

    if mp == "shopee":
        client_cm: Any = ShopeeClient(
            shop_id=int(token_row.shop_id),
            access_token=token_row.access_token,
        )
    else:
        client_cm = TikTokClient(
            shop_id=token_row.shop_id,
            access_token=token_row.access_token,
            app_key=settings.TIKTOK_APP_KEY,
            app_secret=settings.TIKTOK_APP_SECRET,
            shop_cipher=token_row.shop_cipher or settings.TIKTOK_SHOP_CIPHER or None,
            shop_code=token_row.shop_code or settings.TIKTOK_SHOP_CODE or None,
        )

    kontrol_path = KONTROL_PER_MARKETPLACE[mp]
    pembanding_paths = PEMBANDING_PER_MARKETPLACE[mp]
    kandidat_paths = [p for m, p in KANDIDAT_BELUM_TERVERIFIKASI if m == mp]

    # Validate upfront before opening HTTP session so no partial calls happen on bad config
    for check_path in (kontrol_path, *pembanding_paths, *kandidat_paths):
        if is_forbidden_path(check_path):
            raise ValueError(f"Path terlarang tidak boleh dipindai: {_sanitize_path(check_path)}")

    items: list[dict[str, Any]] = []
    async with client_cm as client:
        raw_ctrl = await _probe_single_get(client, kontrol_path)
        kontrol_sig: tuple[int | None, str] | None = None
        if not raw_ctrl["ok"]:
            kontrol_sig = (raw_ctrl["http_status"], raw_ctrl["api_code"])
        items.append(_format_probe_item(kontrol_path, LABEL_KONTROL, raw_ctrl, kontrol_sig))

        for path in pembanding_paths:
            raw_comp = await _probe_single_get(client, path)
            items.append(_format_probe_item(path, LABEL_PEMBANDING, raw_comp, kontrol_sig))

        for path in kandidat_paths:
            raw_cand = await _probe_single_get(client, path)
            items.append(_format_probe_item(path, LABEL_KANDIDAT, raw_cand, kontrol_sig))

    ringkas = {kat: sum(1 for it in items if it["kategori"] == kat) for kat in KATEGORI_VALID}
    return {
        "status": "ok",
        "marketplace": mp,
        "shop_id": str(token_row.shop_id),
        "ringkas": ringkas,
        "hasil": items,
    }
