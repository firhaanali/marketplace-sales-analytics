"""
Mode staging (APP_ENV=staging) — salinan DB prod membawa token toko SUNGGUHAN.

Mengunci dua jaminan yang kalau bocor merusak toko asli:
  - tidak ada scheduler yang jalan (refresh token memutar refresh_token prod,
    flash sale & voucher otomatis dibuat dobel)
  - request non-GET ke router penulis marketplace ditolak; GET tetap jalan
"""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://u:p@localhost/db")
os.environ.setdefault("JWT_SECRET", "uji-" + "x" * 60)

from config.settings import settings  # noqa: E402
from deps.staging import (  # noqa: E402
    tolak_oauth_di_staging,
    tolak_tulis_marketplace_di_staging,
)


@pytest.fixture
def staging(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "staging")


def _req(method: str):
    return SimpleNamespace(method=method)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_staging_tolak_tulis(staging, method):
    with pytest.raises(HTTPException) as e:
        asyncio.run(tolak_tulis_marketplace_di_staging(_req(method)))
    assert e.value.status_code == 403


def test_staging_baca_tetap_boleh(staging):
    asyncio.run(tolak_tulis_marketplace_di_staging(_req("GET")))


def test_staging_tolak_oauth(staging):
    with pytest.raises(HTTPException):
        asyncio.run(tolak_oauth_di_staging())


def test_prod_tidak_terpengaruh(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    asyncio.run(tolak_tulis_marketplace_di_staging(_req("POST")))
    asyncio.run(tolak_oauth_di_staging())


def test_staging_tanpa_scheduler(staging, monkeypatch):
    import main

    dibuat = []
    monkeypatch.setattr(main.asyncio, "create_task",
                        lambda coro: dibuat.append(coro) or coro.close())

    async def jalankan():
        async with main.lifespan(main.app):
            pass

    asyncio.run(jalankan())
    assert dibuat == []
