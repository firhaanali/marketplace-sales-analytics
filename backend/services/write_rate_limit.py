"""
Hard rate limit untuk WRITE actions ke TikTok Shop.
Mencegah runaway loop (bug, atau MCP/AI hallucination) merusak data.

Limit per shop per hour. In-memory (Railway single process).
Drop counter saat restart — acceptable, paling lose tracking 1 jam.
"""

from __future__ import annotations

import time
from collections import defaultdict
from threading import Lock

from fastapi import HTTPException

DEFAULT_LIMIT_PER_HOUR = 100

_HOURLY_COUNTERS: dict[str, list[float]] = defaultdict(list)
_LOCK = Lock()


def _cleanup_window(key: str, window_seconds: int):
    threshold = time.time() - window_seconds
    _HOURLY_COUNTERS[key] = [t for t in _HOURLY_COUNTERS[key] if t > threshold]


def check_and_consume_rate_limit(
    shop_id: str,
    action_category: str = "write",
    limit: int = DEFAULT_LIMIT_PER_HOUR,
):
    key = f"{shop_id}:{action_category}"
    window = 3600

    with _LOCK:
        _cleanup_window(key, window)
        current_count = len(_HOURLY_COUNTERS[key])

        if current_count >= limit:
            oldest = _HOURLY_COUNTERS[key][0]
            seconds_until_free = int(oldest + window - time.time())
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Rate limit terpukul: {current_count}/{limit} write actions per jam "
                    f"untuk shop. Tunggu {seconds_until_free}s atau hubungi admin."
                ),
            )

        _HOURLY_COUNTERS[key].append(time.time())


def get_remaining_quota(shop_id: str, action_category: str = "write",
                         limit: int = DEFAULT_LIMIT_PER_HOUR) -> dict:
    key = f"{shop_id}:{action_category}"
    with _LOCK:
        _cleanup_window(key, 3600)
        used = len(_HOURLY_COUNTERS[key])
    return {
        "limit":     limit,
        "used":      used,
        "remaining": max(0, limit - used),
        "category":  action_category,
    }
