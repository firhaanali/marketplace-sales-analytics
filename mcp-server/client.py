"""
HTTP client untuk Marketplace Sales Analytics backend. Handle login + token refresh otomatis.

Login pakai env MSA_USER + MSA_PASS, cache bearer token in-memory
sampai expire (8h default). Tidak persist ke disk (security).
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional

import httpx


def _muat_env_lokal() -> None:
    """Isi env yang belum di-set dari mcp-server/.env (file ini di-gitignore)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    for baris in open(path, encoding="utf-8"):
        k, sep, v = baris.strip().partition("=")
        if sep and not k.startswith("#"):
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))


class ApiClient:
    """Async-only client untuk backend Marketplace Sales Analytics di Railway."""

    def __init__(self):
        _muat_env_lokal()
        self.base_url = os.environ.get(
            "MSA_BASE_URL",
            "http://localhost:8000",
        ).rstrip("/")
        self.username = os.environ.get("MSA_USER")
        self.password = os.environ.get("MSA_PASS")
        if not self.username or not self.password:
            raise RuntimeError(
                "Env MSA_USER + MSA_PASS wajib di-set untuk MCP server.\n"
                "Contoh: export MSA_USER=superadmin MSA_PASS='...'"
            )
        self._token: Optional[str] = None
        self._token_exp_ts: float = 0.0
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=30)

    async def close(self):
        await self._http.aclose()

    async def _login(self) -> None:
        resp = await self._http.post("/auth/login", json={
            "username": self.username,
            "password": self.password,
        })
        resp.raise_for_status()
        data = resp.json()
        self._token = data.get("access_token")
        if not self._token:
            raise RuntimeError(f"Login gagal: {data}")
        # JWT default 8h expire — refresh setelah 7h supaya aman
        self._token_exp_ts = time.time() + 7 * 3600

    async def _ensure_token(self) -> None:
        if not self._token or time.time() >= self._token_exp_ts:
            await self._login()

    async def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        json: dict | None = None,
    ) -> Any:
        await self._ensure_token()
        headers = {"Authorization": f"Bearer {self._token}"}
        resp = await self._http.request(
            method, path, params=params, json=json, headers=headers,
        )
        if resp.status_code == 401:
            # Token mungkin expire lebih cepat dari estimate — retry sekali
            await self._login()
            headers = {"Authorization": f"Bearer {self._token}"}
            resp = await self._http.request(
                method, path, params=params, json=json, headers=headers,
            )
        resp.raise_for_status()
        ct = resp.headers.get("content-type", "")
        if "json" in ct:
            return resp.json()
        return resp.text

    # ── Convenience wrappers ─────────────────────────────────────────────

    async def get(self, path: str, params: dict | None = None) -> Any:
        return await self._request("GET", path, params=params)

    async def post(self, path: str, json: dict | None = None, params: dict | None = None) -> Any:
        return await self._request("POST", path, params=params, json=json)
