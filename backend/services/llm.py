"""Pemanggil LLM generik lewat OpenRouter (OpenAI-compatible).

Aturan proyek: model/provider lewat env (OPENROUTER_API_KEY, OPENROUTER_MODEL); LLM hanya
merangkum FAKTA yang sudah dihitung kode — jangan pernah menyerahkan perhitungan atau keputusan
uang kepadanya; jangan kirim data pembeli (nama, alamat, telepon). Tanpa kunci → None, dan
pemanggil memakai ringkasan biasa.
"""
from __future__ import annotations

import httpx

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

_URL = "https://openrouter.ai/api/v1/chat/completions"
# Fixed-text reason for the last empty result (HTTP status / finish reason / error type only; never
# provider response text, which can echo request details).
GALAT_TERAKHIR: str | None = None


async def ringkas(sistem: str, fakta: str, maks_token: int = 1500, batas_detik: float = 40) -> str | None:
    global GALAT_TERAKHIR
    if not settings.OPENROUTER_API_KEY:
        GALAT_TERAKHIR = "kunci OpenRouter kosong"
        return None
    try:
        async with httpx.AsyncClient(timeout=batas_detik) as klien:
            r = await klien.post(
                _URL,
                headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
                # Model reasoning (mis. DeepSeek v4.x) menghabiskan jatah token untuk "berpikir" dan
                # membalas kosong bila jatahnya kecil → usaha berpikir dibatasi & jatah dilonggarkan.
                json={"model": settings.OPENROUTER_MODEL, "max_tokens": maks_token, "temperature": 0.2,
                      "reasoning": {"effort": "low"},
                      "messages": [{"role": "system", "content": sistem},
                                   {"role": "user", "content": fakta}]})
        if not r.is_success:
            logger.warning("LLM HTTP %s", r.status_code)
            GALAT_TERAKHIR = f"HTTP {r.status_code}"
            return None
        pilihan = (r.json().get("choices") or [{}])[0]
        teks = (pilihan.get("message") or {}).get("content")
        GALAT_TERAKHIR = None if (teks or "").strip() else f"balasan kosong, finish_reason={pilihan.get('finish_reason')}"
        return (teks or "").strip() or None
    except Exception as e:  # noqa: BLE001 — jangan mencatat URL/kunci; cukup jenis galatnya
        logger.warning("LLM gagal: %s", type(e).__name__)
        GALAT_TERAKHIR = type(e).__name__
        return None


async def diagnosa() -> dict:
    hasil = {"kunci_terisi": bool(settings.OPENROUTER_API_KEY), "model": settings.OPENROUTER_MODEL}
    if not settings.OPENROUTER_API_KEY:
        hasil["galat"] = "OPENROUTER_API_KEY kosong di server (belum terbaca / belum deploy ulang)"
        return hasil
    try:
        async with httpx.AsyncClient(timeout=40) as klien:
            r = await klien.post(
                _URL, headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
                json={"model": settings.OPENROUTER_MODEL, "max_tokens": 600, "temperature": 0,
                      "reasoning": {"effort": "low"},
                      "messages": [{"role": "user", "content": "Balas satu kata: siap"}]})
        hasil["http"] = r.status_code
        try:
            j = r.json()
        except Exception:  # noqa: BLE001
            j = {}
        if r.is_success:
            pilihan = (j.get("choices") or [{}])[0]
            pesan = pilihan.get("message") or {}
            hasil["balasan"] = str(pesan.get("content") or "")[:80]
            hasil["finish_reason"] = pilihan.get("finish_reason")
            hasil["kunci_pesan"] = sorted(pesan.keys())
            hasil["token"] = j.get("usage")
        else:
            hasil["galat"] = str((j.get("error") or {}).get("message") or r.text)[:240]
    except Exception as e:  # noqa: BLE001
        hasil["galat"] = f"{type(e).__name__}"
    return hasil
