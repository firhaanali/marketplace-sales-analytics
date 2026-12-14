"""
Kalender event komersial — dipakai auto flash sale agar tidak monoton.

Sumber (semua gratis, tanpa API key):
  - Nager.Date       → libur nasional tetap (Natal, Kemerdekaan, dll)
  - Aladhan          → konversi Hijriah: Ramadan / Idul Fitri / Idul Adha
  - Deterministik    → tanggal kembar (mega campaign marketplace) & payday

Hasil di-cache per tahun di memori; kalau API mati, event deterministik tetap
jalan (degradasi anggun, flash sale tidak ikut gagal).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import httpx

from config.logging_config import get_logger

logger = get_logger(__name__)

_NAGER = "https://date.nager.at/api/v3/PublicHolidays/{year}/ID"
_ALADHAN_G2H = "https://api.aladhan.com/v1/gToH/01-06-{year}"
_ALADHAN_H2G = "https://api.aladhan.com/v1/hToG/{hd}-{hyear}"

_holiday_cache: dict[int, dict[date, str]] = {}


async def _fetch_national(year: int) -> dict[date, str]:
    out: dict[date, str] = {}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(_NAGER.format(year=year))
            r.raise_for_status()
            for h in r.json():
                try:
                    out[date.fromisoformat(h["date"])] = h.get("localName") or h.get("name") or "Libur"
                except Exception:
                    continue
    except Exception as e:
        logger.warning("Kalender libur nasional gagal: %s", e)
    return out


async def _fetch_islamic(year: int) -> dict[date, str]:
    out: dict[date, str] = {}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(_ALADHAN_G2H.format(year=year))
            r.raise_for_status()
            hy = int(r.json()["data"]["hijri"]["year"])
            for h in (hy - 1, hy, hy + 1):
                for hd, label in (("01-09", "Awal Ramadan"),
                                  ("01-10", "Idul Fitri"),
                                  ("10-12", "Idul Adha")):
                    try:
                        rr = await c.get(_ALADHAN_H2G.format(hd=hd, hyear=h))
                        g = rr.json()["data"]["gregorian"]["date"]
                        d = datetime.strptime(g, "%d-%m-%Y").date()
                        if d.year == year:
                            out[d] = label
                    except Exception:
                        continue
    except Exception as e:
        logger.warning("Kalender Hijriah gagal: %s", e)
    return out


async def _holidays(year: int) -> dict[date, str]:
    if year not in _holiday_cache:
        merged = await _fetch_national(year)
        merged.update(await _fetch_islamic(year))     # Islam menimpa kalau tanggal sama
        _holiday_cache[year] = merged
    return _holiday_cache[year]


def _deterministic(d: date) -> list[tuple[str, str]]:
    ev: list[tuple[str, str]] = []
    if d.day == d.month:
        big = d.day in (9, 10, 11, 12)
        ev.append(("harbolnas" if big else "kembar", f"Tanggal kembar {d.day}.{d.month}"))
    if d.day >= 25 or d.day <= 2:
        ev.append(("payday", "Periode gajian"))
    return ev


async def events_for(d: date) -> list[tuple[str, str]]:
    ev = list(_deterministic(d))
    hol = await _holidays(d.year)
    # Musim belanja Lebaran: puncaknya 14 hari SEBELUM Idul Fitri (beli baju baru),
    # masih ramai s/d 2 hari sesudah.
    for off in range(-2, 15):
        if hol.get(d + timedelta(days=off)) == "Idul Fitri":
            ev.append(("lebaran", "Musim Lebaran"))
            break
    if d in hol:
        lbl = hol[d]
        kind = "lebaran" if lbl in ("Idul Fitri", "Awal Ramadan", "Idul Adha") else "libur"
        if not any(l == lbl for _, l in ev):
            ev.append((kind, lbl))
    return ev


# Bobot per jenis event: (tambahan potongan Rp, bonus jumlah produk, slot pilihan)
_WEIGHT = {
    "lebaran":   (10000, 10, "next"),
    "harbolnas": (10000, 10, "next"),
    "kembar":    (5000,  5,  "noon"),
    "libur":     (5000,  5,  "noon"),
    "payday":    (3000,  3,  "evening"),
}


async def flash_plan(d: date, base_slot: str = "evening") -> dict:
    ev = await events_for(d)
    if not ev:
        return {"boost": 0, "top_n_bonus": 0, "slot": base_slot, "label": "", "events": []}
    best = max(ev, key=lambda e: _WEIGHT.get(e[0], (0, 0, base_slot))[0])
    boost, bonus, slot = _WEIGHT.get(best[0], (0, 0, base_slot))
    return {"boost": boost, "top_n_bonus": bonus, "slot": slot,
            "label": " + ".join(l for _, l in ev), "events": [k for k, _ in ev]}
