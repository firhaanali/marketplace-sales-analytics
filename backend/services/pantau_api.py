"""Weekly: compare the official API lists of TikTok, Shopee and Lazada with last week's and email what changed.

TikTok published platform-campaign reads and coupon writes in Nov 2026 and nobody noticed for a month (re-check of
13 Dec 2026). All three publish their API catalogue as public JSON behind their documentation sites, so a change is
a set difference. Judging whether a new API is useful stays a human (or Claude) task; this only says where to look.
The first run stores a baseline without emailing.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from services.teks_id import mp as nama_mp

logger = get_logger(__name__)

SUMBER = {
    "tiktok": "https://partner.tiktokshop.com/api/v1/document/tree?workspace_id=3&aid=359713&locale=en-US",
    "shopee": "https://open.shopee.com/opservice/api/v1/doc/module/?version=2",
    "lazada": "https://isvconsole.lazada.com/handler/share/apidoc/getApiCategoryMixed.json",
}
DOKUMEN = {
    "tiktok": "https://partner.tiktokshop.com/docv2/page/{kunci}",
    "shopee": "https://open.shopee.com/documents/v2/{kunci}?module=1&type=1",
    "lazada": "https://open.lazada.com/apps/doc/api?path={kunci}",
}
# A list this short means the format changed, not that the platform removed most of its API.
MIN_API = 100
BARIS_MAKS = 25


def daftar_tiktok(data: dict) -> dict[str, list[str]]:
    """The tree is a flat list linked by parent_id; the category is the node right under "API Reference"."""
    simpul = ((data or {}).get("data") or {}).get("document_tree") or []
    per_id = {x.get("document_id"): x for x in simpul if isinstance(x, dict)}
    hasil: dict[str, list[str]] = {}
    for x in per_id.values():
        if not (x.get("is_api_doc") and x.get("document_path")):
            continue
        rantai, cur = [], per_id.get(x.get("parent_id"))
        while cur and len(rantai) < 10:
            rantai.append(str(cur.get("name") or ""))
            cur = per_id.get(cur.get("parent_id"))
        grup = rantai[-2] if len(rantai) >= 2 and rantai[-1] == "API Reference" else (rantai[0] if rantai else "")
        hasil[str(x["document_path"])] = [str(x.get("name") or ""), grup]
    return hasil


def daftar_shopee(data: dict) -> dict[str, list[str]]:
    return {str(i["name"]): [str(i["name"]), str(m.get("module_name") or "")]
            for m in (data or {}).get("modules") or [] for i in m.get("items") or []
            if i.get("type") == 1 and i.get("name")}


def daftar_lazada(data: dict) -> dict[str, list[str]]:
    return {str(a["path"]): [str(a.get("title") or a["path"]), str(c.get("name") or "")]
            for c in (data or {}).get("data") or [] for a in c.get("apiList") or [] if a.get("path")}


PEMBACA = {"tiktok": daftar_tiktok, "shopee": daftar_shopee, "lazada": daftar_lazada}


def _dasar(kunci: str) -> str:
    """TikTok paths carry the version ('create-coupon-202611'): a new version is a new path of the same API."""
    return re.sub(r"-\d{6}$", "", kunci)


def bandingkan(lama: dict[str, list[str]], baru: dict[str, list[str]]) -> dict[str, list[dict]]:
    dasar_lama = {_dasar(k) for k in lama}
    tambah = [{"kunci": k, "judul": v[0], "grup": v[1], "versi_baru": _dasar(k) != k and _dasar(k) in dasar_lama}
              for k, v in baru.items() if k not in lama]
    dasar_baru = {_dasar(k) for k in baru}
    # An old version that disappears because a newer one replaced it is not a removal worth reporting.
    hilang = [{"kunci": k, "judul": v[0], "grup": v[1]} for k, v in lama.items()
              if k not in baru and not (_dasar(k) != k and _dasar(k) in dasar_baru)]
    urut = lambda x: (x["grup"], x["judul"])  # noqa: E731
    return {"baru": sorted(tambah, key=urut), "hilang": sorted(hilang, key=urut)}


def teks_perubahan(perubahan: dict[str, dict[str, list[dict]]]) -> str:
    isi = ["Daftar API resmi marketplace berubah sejak minggu lalu:"]
    for mp, d in perubahan.items():
        if not (d["baru"] or d["hilang"]):
            continue
        isi.append("")
        isi.append(f"{nama_mp(mp)}: {len(d['baru'])} baru, {len(d['hilang'])} hilang")
        for x in d["baru"][:BARIS_MAKS]:
            tanda = " (versi baru)" if x.get("versi_baru") else ""
            isi.append(f"- Baru{tanda}: {x['grup']}, {x['judul']}: {DOKUMEN[mp].format(kunci=x['kunci'])}")
        for x in d["hilang"][:BARIS_MAKS]:
            isi.append(f"- Hilang: {x['grup']}, {x['judul']}")
        lebih = max(0, len(d["baru"]) - BARIS_MAKS) + max(0, len(d["hilang"]) - BARIS_MAKS)
        if lebih:
            isi.append(f"- dan {lebih} lainnya")
    isi += ["", "Yang belum ada di aplikasi bisa dinilai Claude: minta telusuri API baru marketplace."]
    return "\n".join(isi)


async def _unduh(mp: str) -> dict[str, list[str]]:
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": "Mozilla/5.0"}) as c:
        r = await c.get(SUMBER[mp])
    r.raise_for_status()
    daftar = PEMBACA[mp](r.json())
    if len(daftar) < MIN_API:
        raise ValueError(f"hanya {len(daftar)} API terbaca, format daftar mungkin berubah")
    return daftar


async def periksa(db: AsyncSession, kirim: bool = True) -> dict:
    """Download the three lists, diff each with its stored copy, store the new copy, email the changes."""
    from services.warta import peringatan
    perubahan: dict[str, dict] = {}
    galat: dict[str, str] = {}
    for mp in SUMBER:
        try:
            baru = await _unduh(mp)
        except Exception as e:  # noqa: BLE001 — one source failing must not hide the others
            galat[mp] = f"{type(e).__name__}: {str(e)[:150]}"
            logger.warning("Daftar API %s tidak terbaca: %s", mp, galat[mp])
            continue
        kunci = f"pantau_api:{mp}"
        lama_teks = (await db.execute(text("select nilai from push_state where kunci = :k"), {"k": kunci})).scalar()
        if lama_teks:
            perubahan[mp] = bandingkan(json.loads(lama_teks), baru)
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) "
            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
            {"k": kunci, "v": json.dumps(baru, separators=(",", ":"))})
        await db.commit()
    ada = any(d["baru"] or d["hilang"] for d in perubahan.values())
    terkirim = False
    if kirim and ada:
        terkirim = await peringatan("Perubahan API marketplace", teks_perubahan(perubahan), url="/connections?tab=kemampuan")
    bulan = datetime.now(timezone.utc).strftime("%Y-%m")
    for mp, g in galat.items():           # once a month per source: the watch has gone blind
        kunci = f"warta:pantau_api_galat:{mp}:{bulan}"
        if kirim and not (await db.execute(text("select 1 from push_state where kunci = :k"), {"k": kunci})).scalar():
            if await peringatan("Pemantau API tidak bisa membaca daftar",
                                f"Daftar API {nama_mp(mp)} tidak terbaca ({g}). Perubahan API {nama_mp(mp)} tidak "
                                "terpantau sampai ini dibetulkan.", url="/connections?tab=kemampuan"):
                await db.execute(text("INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) "
                                      "ON CONFLICT (kunci) DO NOTHING"), {"k": kunci, "v": bulan})
                await db.commit()
    return {"perubahan": perubahan, "galat": galat, "terkirim": terkirim}
