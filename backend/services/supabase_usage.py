"""Supabase Free quotas: database size 500 MB and egress 5 GB per month count toward the organization's
billing quota (going over starts a grace period, then restrictions). The disk is fixed at 2 GB, and at
95% Supabase puts the database into read-only mode, so every sync write fails.

Database size is read from Postgres. Egress and disk come from the project's Prometheus metrics
(Management API, an access token with Logs read-only); without SUPABASE_ACCESS_TOKEN only the size
is watched. Egress is an estimate: bytes the database host transmitted, summed per calendar month from
hourly samples. The dashboard Usage page remains the billing figure.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings

logger = get_logger(__name__)

KUOTA_DB_MB = 500
KUOTA_EGRESS_GB = 5
DISK_READ_ONLY = 0.95
BATAS_PERINGATAN = 0.8
MIN_JAM_DATA = 24
KUNCI = "supabase:metrik"
_WIB = timezone(timedelta(hours=7))

_BARIS = re.compile(r"^([A-Za-z_:][\w:]*)(?:\{([^}]*)\})?\s+(\S+)")
_LABEL = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')


def ref_proyek(url: str | None = None) -> str | None:
    """The shared pooler logs in as postgres.<project ref>, so the ref comes from DATABASE_URL."""
    try:
        user = make_url(url or settings.DATABASE_URL).username or ""
    except Exception:  # noqa: BLE001
        return None
    m = re.fullmatch(r"postgres\.([a-z]{20})", user)
    return m.group(1) if m else None


def baca_metrik(teks: str) -> dict:
    perangkat: dict[str, float] = {}
    disk: dict[str, float] = {}
    for baris in teks.splitlines():
        m = _BARIS.match(baris)
        if not m:
            continue
        nama, label = m.group(1), dict(_LABEL.findall(m.group(2) or ""))
        try:
            nilai = float(m.group(3))
        except ValueError:
            continue
        # Loopback is Postgres talking to Supabase's own services on the same host, not egress.
        if nama == "node_network_transmit_bytes_total" and label.get("device") != "lo":
            perangkat[label.get("device", "?")] = perangkat.get(label.get("device", "?"), 0.0) + nilai
        elif nama in ("node_filesystem_size_bytes", "node_filesystem_avail_bytes") and label.get("mountpoint") == "/data":
            disk[nama] = nilai
    ukuran, sisa = disk.get("node_filesystem_size_bytes"), disk.get("node_filesystem_avail_bytes")
    return {
        "terkirim": sum(perangkat.values()) if perangkat else None,
        "perangkat": perangkat,
        "disk_persen": round((1 - sisa / ukuran) * 100, 1) if ukuran and sisa is not None else None,
    }


def _awal_bulan(t: datetime) -> datetime:
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _awal_bulan_berikut(t: datetime) -> datetime:
    return _awal_bulan(t).replace(year=t.year + t.month // 12, month=t.month % 12 + 1)


def tambah_sampel(state: dict | None, terkirim: float, sekarang: datetime) -> dict:
    bulan = sekarang.strftime("%Y-%m")
    if not state or state.get("counter") is None:
        return {"bulan": bulan, "bytes": 0.0, "counter": terkirim,
                "sejak": sekarang.isoformat(), "terakhir": sekarang.isoformat()}
    # The counter restarts from zero when the database host restarts.
    delta = terkirim - state["counter"] if terkirim >= state["counter"] else terkirim
    if state.get("bulan") != bulan:
        return {"bulan": bulan, "bytes": delta, "counter": terkirim,
                "sejak": _awal_bulan(sekarang).isoformat(), "terakhir": sekarang.isoformat()}
    return {**state, "bytes": state["bytes"] + delta, "counter": terkirim, "terakhir": sekarang.isoformat()}


def ringkas_egress(state: dict | None, sekarang: datetime) -> dict | None:
    if not state or state.get("bulan") != sekarang.strftime("%Y-%m"):
        return None
    sejak, terakhir = datetime.fromisoformat(state["sejak"]), datetime.fromisoformat(state["terakhir"])
    jam = (terakhir - sejak).total_seconds() / 3600
    jam_bulan = (_awal_bulan_berikut(sekarang) - _awal_bulan(sekarang)).total_seconds() / 3600
    gb = state["bytes"] / 1e9
    proyeksi = round(gb / jam * jam_bulan, 2) if jam >= MIN_JAM_DATA else None
    return {"gb": round(gb, 2), "proyeksi_gb": proyeksi, "kuota_gb": KUOTA_EGRESS_GB,
            "sejak": state["sejak"], "terakhir": state["terakhir"]}


async def ukuran_db_mb(db: AsyncSession) -> float:
    # Same query as Supabase's database-size guide: every database on the instance counts.
    b = (await db.execute(text("select sum(pg_database_size(datname)) from pg_database"))).scalar()
    return round(float(b or 0) / 1e6, 1)


async def _baca_state(db: AsyncSession) -> dict | None:
    v = (await db.execute(text("select nilai from push_state where kunci = :k"), {"k": KUNCI})).scalar()
    try:
        return json.loads(v) if v else None
    except ValueError:
        return None


async def _simpan_state(db: AsyncSession, state: dict) -> None:
    await db.execute(text(
        "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) "
        "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
        {"k": KUNCI, "v": json.dumps(state)})
    await db.commit()


async def _ambil_metrik(ref: str) -> str:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://api.supabase.com/v1/projects/{ref}/analytics/endpoints/metrics",
                        headers={"Authorization": f"Bearer {settings.SUPABASE_ACCESS_TOKEN}"})
    r.raise_for_status()
    return r.text


def _izin_kurang(resp: httpx.Response) -> str | None:
    """A 403 lists the scoped-token permissions it lacked; only those names are kept, not the provider text."""
    try:
        izin = resp.json().get("missing_permissions") or []
    except ValueError:
        return None
    return ", ".join(str(i) for i in izin if re.fullmatch(r"[a-z_]{1,64}", str(i))) or None


async def sampel(db: AsyncSession) -> dict | None:
    """Hourly: add the egress since the last sample to this month's total and keep the latest disk use."""
    ref = ref_proyek()
    if not (settings.SUPABASE_ACCESS_TOKEN and ref):
        return None
    state = await _baca_state(db) or {}
    sekarang = datetime.now(timezone.utc)
    try:
        m = baca_metrik(await _ambil_metrik(ref))
    except httpx.HTTPStatusError as e:
        state["galat"] = f"HTTP {e.response.status_code}"
        kurang = _izin_kurang(e.response)
        if kurang:
            state["galat"] += f", izin kurang: {kurang}"
    except httpx.HTTPError as e:
        state["galat"] = type(e).__name__
    else:
        if m["terkirim"] is not None:
            state = tambah_sampel(state, m["terkirim"], sekarang)
        state.update(disk_persen=m["disk_persen"], perangkat=m["perangkat"], galat=None)
    if state.get("galat"):
        logger.warning("Metrik Supabase gagal dibaca: %s", state["galat"])
    await _simpan_state(db, state)
    return state


async def ringkasan(db: AsyncSession, state: dict | None = None) -> dict:
    if state is None:
        state = await _baca_state(db)
    sekarang = datetime.now(timezone.utc)
    return {
        "db_mb": await ukuran_db_mb(db),
        "kuota_db_mb": KUOTA_DB_MB,
        "metrik_aktif": bool(settings.SUPABASE_ACCESS_TOKEN and ref_proyek()),
        "egress": ringkas_egress(state, sekarang),
        "disk_persen": (state or {}).get("disk_persen"),
        "perangkat": (state or {}).get("perangkat"),
        "galat": (state or {}).get("galat"),
    }


def peringatan(r: dict) -> list[str]:
    baris = []
    if r["db_mb"] >= KUOTA_DB_MB * BATAS_PERINGATAN:
        baris.append(f"• Ukuran database {r['db_mb']:.0f} MB dari kuota {KUOTA_DB_MB} MB")
    if r["disk_persen"] is not None and r["disk_persen"] >= BATAS_PERINGATAN * 100:
        baris.append(f"• Disk terpakai {r['disk_persen']}%. Di {DISK_READ_ONLY:.0%} database hanya bisa dibaca")
    e = r["egress"]
    if e and e["proyeksi_gb"] is not None and e["proyeksi_gb"] >= KUOTA_EGRESS_GB * BATAS_PERINGATAN:
        baris.append(f"• Egress bulan ini {e['gb']} GB, perkiraan sebulan {e['proyeksi_gb']} GB dari kuota {KUOTA_EGRESS_GB} GB")
    # Access tokens expire (30–90 days by default): without this the egress watch would just stop quietly.
    if str(r.get("galat") or "").startswith(("HTTP 401", "HTTP 403")):
        baris.append(f"• Token pemantau Supabase ditolak ({r['galat']}), kemungkinan sudah kedaluwarsa. "
                     "Buat token baru (izin Logs read-only), ganti SUPABASE_ACCESS_TOKEN di Railway, lalu Deploy")
    return baris


async def periksa(db: AsyncSession) -> dict:
    """Sample, then Telegram once per WIB day while any quota is past BATAS_PERINGATAN."""
    from services.jadwal_harian import sudah_hari_ini, tandai
    from services.warta import peringatan as warta
    r = await ringkasan(db, await sampel(db))
    baris = peringatan(r)
    hari = datetime.now(_WIB).date()
    if baris and not await sudah_hari_ini(db, "warta:supabase_kuota", hari):
        teks = ("Pemakaian database di Supabase perlu dicek:\n" + "\n".join(baris)
                + "\n\nAngka resminya ada di Supabase, menu Usage. Kalau memang mendekati batas, minta Claude "
                  "mengurangi pemakaiannya (log lama atau frekuensi backup).")
        if await warta("Kuota Supabase hampir habis", teks, url="/connections"):
            await tandai(db, "warta:supabase_kuota", hari)
    return r
