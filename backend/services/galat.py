"""Error text that may be returned to the browser.

Marketplace clients raise ValueError/RuntimeError carrying the marketplace's own code and message, without URL or
token (shopee_client._cek_status, lazada_client._request, tiktok_client): that message is the useful part of a probe
or a failed write, so it passes through. Database errors are different: SQLAlchemy/asyncpg messages carry the SQL and
its bound values (buyer names, order data), so the browser gets a reference and the log gets the detail. A raw
httpx.HTTPStatusError names its full URL, query string included.
"""
from __future__ import annotations

from uuid import uuid4

import httpx

from config.logging_config import get_logger

logger = get_logger(__name__)


def _dari_database(e: BaseException) -> bool:
    return type(e).__module__.split(".")[0] in ("sqlalchemy", "asyncpg")


def pesan_galat(e: BaseException) -> str:
    if _dari_database(e):
        ref = uuid4().hex[:8]
        logger.error("Galat database (ref %s): %s", ref, e)
        return f"Kesalahan database (ref {ref}); detail ada di log server."
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code} {e.request.method} {e.request.url.path}"
    return str(e)
