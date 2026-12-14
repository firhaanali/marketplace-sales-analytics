"""Opportunity AI — briefing naratif di atas Opportunity Engine.

Menerima FAKTA terukur dari opportunity_engine (bukan data mentah) lalu meminta LLM proyek
(OpenRouter, model lewat env) memprioritaskan, menjelaskan kenapa penting, dan menyusun rencana
aksi mingguan. Grounding ketat: model dilarang mengarang angka.
"""
from __future__ import annotations

import json

from config.settings import settings
from services import llm
from config import profil

_SYSTEM = f"Kamu analis bisnis untuk {profil.NAMA_TOKO}, seller fashion di TikTok Shop, Shopee, dan Lazada.\n" + """Kamu diberi DAFTAR PELUANG terukur yang sudah dihitung dari data penjualan & listing toko.
Tugasmu: ubah daftar mentah itu jadi briefing yang tajam & actionable untuk owner toko.

ATURAN KETAT:
- JANGAN mengarang angka. Hanya gunakan angka (qty, harga, potensi omzet) yang ada di data.
- Fokus ke aksi konkret yang bisa dieksekusi minggu ini, bukan teori.
- Bahasa Indonesia, ringkas, langsung ke poin. Owner sibuk.
- Prioritaskan by dampak omzet nyata, bukan sekadar urutan yang diberikan.

FORMAT OUTPUT (markdown):
## Ringkasan
2-3 kalimat kondisi & fokus utama minggu ini.

## 3 Aksi Prioritas
Untuk tiap aksi: judul tebal, 1 kalimat kenapa penting (pakai angka), lalu langkah konkret.

## Pola yang Terlihat
1-2 insight lintas-peluang (mis. "Lazada konsisten tertinggal listing top-seller").

## Quick Win
1 aksi paling mudah-cepat dengan dampak bagus."""


async def generate_briefing(data: dict) -> dict | None:
    if not settings.OPENROUTER_API_KEY:
        return None

    opps = data.get("opportunities", [])
    if not opps:
        return None

    facts = {
        "total_peluang": data.get("total"),
        "by_type": data.get("by_type"),
        "by_severity": data.get("by_severity"),
        "potensi_total_bulan": data.get("potensi_total_bulan"),
        "marketplace_terhubung": data.get("connected"),
        "peluang": [
            {
                "tipe": o["type"],
                "prioritas": o["severity"],
                "produk": o["product_name"],
                "marketplace": o["marketplace"],
                "ringkas": o["detail"],
                "aksi": o["action"],
                "potensi_omzet_bulan": o["potensi_omzet_bulan"],
            }
            for o in opps[:40]
        ],
    }

    text = await llm.ringkas(_SYSTEM, "Berikut daftar peluang penjualan toko (JSON). Buat briefing sesuai "
                             "format.\n\n" + json.dumps(facts, ensure_ascii=False), maks_token=2500, batas_detik=90)
    return {"briefing": text.strip(), "model": settings.OPENROUTER_MODEL, "source": "openrouter"} if text else None
