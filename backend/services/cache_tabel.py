"""In-memory results that stay valid until one of their source tables is written (Railway runs one replica).

Supabase Free counts every byte the database sends out (5 GB a month). On 14 Dec 2026 egress was on course for
about 16 GB: the three stock snapshots and the warehouse ledger were read in full roughly five times an hour, by
pages (Dashboard, Restock, Stok Gudang, Rekomendasi Voucher, Peluang) and background jobs alike, and between writes
every read returned the same rows.

The fingerprint is Postgres' own write counters for the source tables (pg_stat_user_tables: rows inserted,
updated, deleted): one small query, and no writer has to remember to invalidate anything. Postgres publishes those
counters shortly after a commit (normally within a second, at worst about a minute), and a result is never kept
longer than UMUR_MAKS_S, so time-dependent windows drift by minutes at most. Anything that WRITES to a store from
these numbers asks for fresh data (segar=True).
"""
from __future__ import annotations

import copy
import time
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

UMUR_MAKS_S = 600
_CACHE: dict[str, tuple[tuple, float, Any]] = {}
STATISTIK = {"kena": 0, "muat": 0}


async def sidik(db: AsyncSession, tabel: tuple[str, ...]) -> tuple:
    rows = (await db.execute(text(
        "select relname, n_tup_ins, n_tup_upd, n_tup_del from pg_stat_user_tables "
        "where schemaname = 'public' and relname = any(:t) order by relname"), {"t": list(tabel)})).all()
    return tuple(tuple(r) for r in rows)


async def ambil(db: AsyncSession, kunci: str, tabel: tuple[str, ...], muat: Callable[[], Awaitable[Any]],
                segar: bool = False) -> Any:
    """`muat()` once per change of `tabel`; callers get their own copy, so mutating it cannot leak."""
    s = await sidik(db, tabel)
    c = _CACHE.get(kunci)
    if not segar and c and c[0] == s and time.monotonic() - c[1] < UMUR_MAKS_S:
        STATISTIK["kena"] += 1
        return copy.deepcopy(c[2])
    hasil = await muat()
    STATISTIK["muat"] += 1
    _CACHE[kunci] = (s, time.monotonic(), hasil)
    return copy.deepcopy(hasil)


def lupakan() -> None:
    _CACHE.clear()
