"""Bounded, read-only affiliate API diagnostics; never returns response values."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from config.settings import settings
from models.models import OAuthToken
from services.tiktok_client import _sign

# Only documented read-only searches; body and parameters are fixed.
SEARCHES = (
    ("open_collaborations", "/affiliate_seller/202412/open_collaborations/search", "seller.affiliate_collaboration.read", 5, "open_collaborations"),
    ("marketplace_creators", "/affiliate_seller/202608/marketplace_creators/search", "seller.creator_marketplace.read", 12, "creators"),
    ("sample_applications", "/affiliate_seller/202508/sample_applications/search", "seller.affiliate_collaboration.read", 5, "sample_applications"),
)
# Never echo arbitrary upstream field names, values, tokens, or error text.
SAFE_FIELDS = {"id", "status", "product", "seller_sku", "sku_name", "order_id", "creator", "creator_user_id", "open_collaborations", "creators", "sample_applications", "total_count", "next_page_token", "current_commission", "showcase_creator_count", "content_creator_count"}
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _fields(value):
    if isinstance(value, dict):
        return set(value).intersection(SAFE_FIELDS) | set().union(*(_fields(v) for v in value.values()))
    if isinstance(value, list):
        return set().union(*(_fields(v) for v in value))
    return set()


def _bentuk(value, depth=0):
    """Key tree with value TYPES only (never values), first list element, depth-limited."""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {str(k)[:40]: _bentuk(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        return [_bentuk(value[0], depth + 1)] if value else []
    return type(value).__name__


async def probe(db):
    rows = (await db.execute(select(OAuthToken).where(
        OAuthToken.marketplace == "tiktok", OAuthToken.is_active == True,  # noqa: E712
        OAuthToken.expires_at > datetime.now(timezone.utc),
    ).limit(2))).scalars().all()
    if len(rows) != 1:
        return {"status": "token_tidak_tunggal", "hasil": []}
    row = rows[0]
    if not row.shop_cipher or not row.access_token or not settings.TIKTOK_APP_KEY or not settings.TIKTOK_APP_SECRET:
        return {"status": "kredensial_atau_cipher_tidak_lengkap", "hasil": []}

    results = []
    async with httpx.AsyncClient(base_url=settings.TIKTOK_API_BASE, timeout=15,
                                 headers={"content-type": "application/json", "x-tts-access-token": row.access_token}) as client:
        for name, path, scope, size, items_key in SEARCHES:
            item = {"api": name, "path": path, "metode": "POST search", "scope": scope,
                    "http_status": None, "kode_api": None, "request_id": None,
                    "jumlah": None, "halaman_berikutnya": None, "field": []}
            payload = json.dumps({}, separators=(",", ":"))
            params = {"_path": path, "app_key": settings.TIKTOK_APP_KEY,
                      "timestamp": str(int(time.time())), "shop_cipher": row.shop_cipher, "page_size": size}
            params["sign"] = _sign(params, settings.TIKTOK_APP_SECRET, payload)
            params.pop("_path")
            try:
                response = await client.post(path, params=params, content=payload)
                item["http_status"] = response.status_code
                try:
                    body = response.json()
                except ValueError:
                    body = {}
                if not isinstance(body, dict):
                    raise ValueError("invalid response")
                code = body.get("code")
                if isinstance(code, int) or (isinstance(code, str) and code.isdigit() and len(code) <= 12):
                    item["kode_api"] = code
                request_id = body.get("request_id")
                if isinstance(request_id, str) and SAFE_ID.fullmatch(request_id):
                    item["request_id"] = request_id
                if response.status_code in (401, 403) or str(code) in ("105001", "105005"):
                    item["status"] = "izin_ditolak"
                elif response.status_code >= 400 or code not in (0, "0"):
                    item["status"] = "request_tidak_valid" if response.status_code in (400, 422) else "gagal"
                else:
                    data = body.get("data")
                    records = data.get(items_key) if isinstance(data, dict) else None
                    if not isinstance(records, list):
                        item["status"] = "format_tidak_dikenal"
                    else:
                        item.update(status="sukses" if records else "kosong", jumlah=len(records),
                                    halaman_berikutnya=bool(data.get("next_page_token")), field=sorted(_fields(data)),
                                    bentuk=_bentuk(records[0]) if records else None)
            except httpx.TimeoutException:
                item["status"] = "timeout"
            except (httpx.HTTPError, ValueError, TypeError):
                item["status"] = "gagal"
            results.append(item)
    results.append({"api": "seller_affiliate_orders", "status": "TIDAK DITEMUKAN", "alasan": "Kontrak path/metode resmi belum dapat diverifikasi."})
    return {"status": "selesai", "hasil": results}
