"""Kandidat kreator affiliate: dikumpulkan pelan di latar, disaring & diperingkat dari database.

Pencarian kreator TikTok hanya 12–20 per halaman dan batas lajunya ketat (dua panggilan
beruntun sudah 429), jadi memfilter langsung per panggilan menghasilkan halaman nyaris kosong.
Di sini satu halaman diambil tiap JEDA_HALAMAN_DETIK sampai MAKS_HALAMAN, sekali seminggu;
tiap putaran juga mencatat snapshot mingguan — satu-satunya cara mengukur "penjualan konsisten"
karena TikTok hanya memberi angka saat ini.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config import profil

logger = get_logger(__name__)

MAKS_HALAMAN = 20
JEDA_HALAMAN_DETIK = 240
JEDA_DIBATASI_DETIK = 900
# TikTok ignores `search_text` (25 Nov 2026: searching "kreator_satu" returned unrelated creators), so
# every round sees roughly the same creators; a daily round only refreshes their numbers & snapshots.
JEDA_PUTARAN = timedelta(days=1)
# Kriteria yang terbukti dipakai TikTok di pencarian (lihat uji-filter). Kosong = saring lokal saja.
FILTER_API: dict = {}

# Syarat awal disetujui user 2026-11-15.
KATEGORI_FASHION = {"Pakaian & Dalaman Wanita", "Muslim Fashion"}
MIN_PEREMPUAN_PCT = 55
MIN_PENGIKUT = 10_000
# Lowered from 5 (25 Nov 2026): the creator selling ~89% of affiliate orders (kreator_satu) is level 4.
# Level measures TikTok-wide history, not how well a creator sells to our buyers.
MIN_LEVEL = 3
USIA_PEMBELI = profil.USIA_PEMBELI   # buyer age bands of this shop

STATUS: dict = {"putaran_mulai": None, "halaman": 0, "search_key": "", "token": "", "terakhir": None, "pesan": None}


def _angka(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _json(v):
    """JSONB dari text() bisa sudah ter-decode atau masih string, tergantung codec koneksi."""
    return json.loads(v) if isinstance(v, str) else v


def baris(k: dict) -> dict | None:
    if not k.get("username"):
        return None
    g = (k.get("top_follower_demographics") or {}).get("major_gender") or {}
    pct = _angka(g.get("percentage"))
    if pct is not None:
        pct = pct / 100 if pct > 100 else pct * 100 if pct <= 1 else pct
    return {
        "username": str(k["username"])[:100],
        "creator_open_id": k.get("creator_open_id"),
        "nickname": k.get("nickname"),
        "avatar_url": (k.get("avatar") or {}).get("url"),
        "follower_count": k.get("follower_count"),
        "creator_level": (k.get("creator_profile") or {}).get("creator_level"),
        "category_ids": json.dumps(k.get("category_ids") or []),
        "kategori": json.dumps(k.get("kategori") or []),
        "gender": (g.get("gender") or "").upper() or None,
        "gender_pct": pct,
        "usia": json.dumps((k.get("top_follower_demographics") or {}).get("age_ranges") or []),
        "avg_video_view": k.get("avg_ec_video_view_count"),
        "avg_live_uv": k.get("avg_ec_live_uv"),
        "gmv": _angka((k.get("gmv") or {}).get("amount")),
        "gmv_video": _angka((k.get("video_gmv") or {}).get("amount")),
        "gmv_live": _angka((k.get("live_gmv") or {}).get("amount")),
        "mata_uang": (k.get("gmv") or {}).get("currency"),
        "gmv_range": (k.get("gmv_range") or {}).get("formatted_range"),
    }


async def simpan(db: AsyncSession, rekaman: list[dict]) -> int:
    rows = [r for r in (baris(k) for k in rekaman) if r]
    if not rows:
        return 0
    await db.execute(text("""
      insert into kreator_kandidat (username, nickname, avatar_url, follower_count, creator_level,
        category_ids, kategori, gender, gender_pct, usia, avg_video_view, avg_live_uv,
        gmv, gmv_video, gmv_live, mata_uang, gmv_range)
      values (:username, :nickname, :avatar_url, :follower_count, :creator_level,
        cast(:category_ids as jsonb), cast(:kategori as jsonb), :gender, :gender_pct, cast(:usia as jsonb),
        :avg_video_view, :avg_live_uv, :gmv, :gmv_video, :gmv_live, :mata_uang, :gmv_range)
      on conflict (username) do update set nickname = excluded.nickname, avatar_url = excluded.avatar_url,
        follower_count = excluded.follower_count, creator_level = excluded.creator_level,
        category_ids = excluded.category_ids, kategori = excluded.kategori, gender = excluded.gender,
        gender_pct = excluded.gender_pct, usia = excluded.usia, avg_video_view = excluded.avg_video_view,
        avg_live_uv = excluded.avg_live_uv, gmv = excluded.gmv, gmv_video = excluded.gmv_video,
        gmv_live = excluded.gmv_live, mata_uang = excluded.mata_uang, gmv_range = excluded.gmv_range,
        terakhir_dilihat = now()
    """), rows)
    await db.execute(text("""
      insert into kreator_snapshot (username, minggu, gmv, follower_count, avg_video_view, avg_live_uv)
      values (:username, date_trunc('week', now())::date, :gmv, :follower_count, :avg_video_view, :avg_live_uv)
      on conflict (username, minggu) do update set gmv = excluded.gmv, follower_count = excluded.follower_count,
        avg_video_view = excluded.avg_video_view, avg_live_uv = excluded.avg_live_uv
    """), rows)
    await db.commit()
    # ID undangan disimpan terpisah: kolomnya dari migrasi 061 — bila belum
    # diterapkan, pengumpul kandidat tetap jalan tanpa ID.
    punya_id = [r for r in rows if r.get("creator_open_id")]
    if punya_id:
        try:
            await db.execute(text(
                "update kreator_kandidat set creator_open_id = :creator_open_id where username = :username"),
                punya_id)
            await db.commit()
        except ProgrammingError:
            await db.rollback()
    return len(rows)


async def satu_halaman(db: AsyncSession) -> dict:
    from services.tiktok_affiliate import cari
    if STATUS["putaran_mulai"] is None:
        STATUS.update(putaran_mulai=datetime.now(timezone.utc).isoformat(), halaman=0, search_key="", token="")
    hasil = await cari(db, "kreator", STATUS["token"], 20, STATUS["search_key"], filter_body=dict(FILTER_API),
                       dengan_id=True)
    STATUS.update(terakhir=datetime.now(timezone.utc).isoformat(), pesan=hasil.get("status"))
    if hasil.get("status") not in ("sukses", "kosong"):
        if hasil.get("status") != "dibatasi":
            # Token halaman bisa kedaluwarsa selama jeda panjang — mulai ulang dari halaman 1, jangan
            # mengulang token mati selamanya.
            STATUS.update(putaran_mulai=None, halaman=0, token="", search_key="")
        return {"status": hasil.get("status"), "tersimpan": 0}
    n = await simpan(db, hasil.get("data") or [])
    STATUS["halaman"] += 1
    STATUS.update(search_key=hasil.get("search_key") or STATUS["search_key"], token=hasil.get("halaman_berikutnya") or "")
    selesai = not STATUS["token"] or not STATUS["search_key"] or STATUS["halaman"] >= MAKS_HALAMAN
    if selesai:
        STATUS.update(putaran_mulai=None, token="", search_key="")
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('kreator_putaran_selesai', :v, now()) "
            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
            {"v": datetime.now(timezone.utc).isoformat()})
        await db.commit()
        await kabari_teratas(db)
    return {"status": "sukses", "tersimpan": n, "putaran_selesai": selesai}


_ID_DICARI: dict[str, float] = {}   # username -> last lookup (memory; a redeploy only retries once)
JEDA_CARI_ULANG_ID = 7 * 86400


async def cari_id_terbukti(db: AsyncSession) -> dict | None:
    """Look up the invite ID of ONE creator who already sold our products but is not in the pool yet.

    Target-collaboration invites need `creator_open_id`, which affiliate orders do not carry. Search
    by `keyword` and accept only an exact username match, so a search that ignores the keyword can
    never attach the wrong creator. None = nothing to look up (no TikTok call made)."""
    from services.aksi_komisi_kreator import TINGKAT_PCS_30, dikecualikan
    from services.kreator_undangan import MIN_QTY_TERBUKTI, qty_konten
    from services.tiktok_affiliate import cari
    from services.tiktok_affiliate_pesanan import muat
    data = await muat(db, 60)
    try:
        ada = {r[0].lower() for r in (await db.execute(text(
            "select username from kreator_kandidat where creator_open_id is not null"))).all()}
        ada |= {r[0].lower() for r in (await db.execute(text("select username from kreator_undangan"))).all()}
    except ProgrammingError:
        await db.rollback()
        return None
    sekarang = time.time()
    for k in data.get("kreator") or []:
        u = k["username"]
        # Already in one of our collaborations: only worth an ID when big enough for a commission tier.
        tingkat = qty_konten(k) >= TINGKAT_PCS_30 and not dikecualikan(u)
        if (u.lower() in ada or (k.get("kolaborasi_target") and not tingkat) or qty_konten(k) < MIN_QTY_TERBUKTI
                or sekarang - _ID_DICARI.get(u.lower(), 0) < JEDA_CARI_ULANG_ID):
            continue
        hasil = await cari(db, "kreator", "", 20, filter_body={"keyword": u}, dengan_id=True)
        if hasil.get("status") == "dibatasi":
            return {"status": "dibatasi", "username": u}
        _ID_DICARI[u.lower()] = sekarang
        cocok = [r for r in hasil.get("data") or [] if str(r.get("username") or "").lower() == u.lower()]
        if cocok:
            await simpan(db, cocok)
        logger.info("ID kreator terbukti @%s: %s", u, "ketemu" if cocok else hasil.get("status"))
        return {"status": hasil.get("status"), "username": u, "ketemu": bool(cocok)}
    return None


async def perlu_putaran(db: AsyncSession) -> bool:
    """Putaran berjalan, atau putaran SELESAI terakhir sudah lebih dari seminggu lalu. Penandanya di DB:
    status putaran di memori hilang saat redeploy, dan putaran yang terputus harus diulang."""
    if STATUS["putaran_mulai"] is not None:
        return True
    selesai = (await db.execute(text("select nilai from push_state where kunci = 'kreator_putaran_selesai'"))).scalar()
    return selesai is None or datetime.now(timezone.utc) - datetime.fromisoformat(selesai) > JEDA_PUTARAN


def _skor(r, konsisten: float | None, gmv_maks: float, live_uv_maks: float) -> tuple[float, list[str]]:
    """Weights favour LIVE selling: our proven affiliate sales are 99% LIVE (25 Nov 2026), while
    follower count and level did not predict them. Followers no longer score at all."""
    alasan = []
    perempuan = min(1.0, max(0.0, (float(r.gender_pct) - MIN_PEREMPUAN_PCT) / (100 - MIN_PEREMPUAN_PCT)))
    usia = list(_json(r.usia) or [])[:2]
    cocok_usia = any((m := re.search(r"\d+", str(u))) and m.group() in USIA_PEMBELI for u in usia)
    if cocok_usia:
        alasan.append("Usia pengikut 25–44")
    gmv = math.log10(1 + float(r.gmv)) / math.log10(1 + gmv_maks) if gmv_maks > 0 else 0
    porsi_live = min(1.0, float(r.gmv_live or 0) / float(r.gmv)) if float(r.gmv or 0) > 0 else 0
    uv = float(r.avg_live_uv or 0)
    live_uv = math.log10(1 + uv) / math.log10(1 + live_uv_maks) if live_uv_maks > 0 else 0
    if porsi_live >= 0.5:
        alasan.append("Jualan lewat LIVE")
    if konsisten is not None and konsisten >= 0.75:
        alasan.append("GMV konsisten")
    skor = (25 * perempuan + 10 * cocok_usia + 15 * gmv + 25 * porsi_live + 10 * live_uv
            + 15 * (0.5 if konsisten is None else konsisten))
    return round(skor, 1), alasan


async def daftar(db: AsyncSession, offset: int, limit: int) -> dict:
    try:
        total = (await db.execute(text("select count(*) from kreator_kandidat"))).scalar() or 0
        rows = (await db.execute(text("""
          select k.*, (
            select json_agg(json_build_object('m', s.minggu, 'g', s.gmv) order by s.minggu desc)
            from (select * from kreator_snapshot where username = k.username order by minggu desc limit 4) s
          ) as riwayat
          from kreator_kandidat k
          where k.follower_count >= :pengikut and k.gender = 'FEMALE' and k.gender_pct >= :pct
            and k.creator_level >= :level and coalesce(k.gmv, 0) > 0
        """), {"pengikut": MIN_PENGIKUT, "pct": MIN_PEREMPUAN_PCT, "level": MIN_LEVEL})).all()
    except ProgrammingError as e:
        await db.rollback()
        if "does not exist" in str(e):
            return {"status": "migrasi_belum", "items": [], "total_dipindai": 0, "lolos": 0}
        raise
    lolos = []
    for r in rows:
        kategori = list(_json(r.kategori) or [])
        if not kategori or kategori[0] not in KATEGORI_FASHION:
            continue
        riwayat = _json(r.riwayat) or []
        konsisten = sum(1 for x in riwayat if (x.get("g") or 0) > 0) / 4 if len(riwayat) >= 4 else None
        if konsisten is not None and konsisten < 0.75:
            continue
        lolos.append((r, konsisten, len(riwayat)))
    gmv_maks = max((float(r.gmv) for r, _, _ in lolos), default=0)
    live_uv_maks = max((float(r.avg_live_uv or 0) for r, _, _ in lolos), default=0)
    items = []
    for r, konsisten, minggu in lolos:
        skor, alasan = _skor(r, konsisten, gmv_maks, live_uv_maks)
        items.append({
            "username": r.username, "nickname": r.nickname, "avatar_url": r.avatar_url,
            "follower_count": r.follower_count, "creator_level": r.creator_level,
            "kategori": _json(r.kategori) or [], "gender_pct": float(r.gender_pct), "usia": _json(r.usia) or [],
            "avg_video_view": r.avg_video_view, "avg_live_uv": r.avg_live_uv,
            "gmv": float(r.gmv), "gmv_video": float(r.gmv_video or 0), "gmv_live": float(r.gmv_live or 0),
            "mata_uang": r.mata_uang, "minggu_tercatat": minggu, "konsisten": konsisten,
            "skor": skor, "alasan": alasan, "terakhir_dilihat": r.terakhir_dilihat.isoformat(),
        })
    items.sort(key=lambda x: x["skor"], reverse=True)
    return {
        "status": "sukses", "total_dipindai": total, "lolos": len(items),
        "items": items[offset:offset + limit], "berikutnya": offset + limit if offset + limit < len(items) else None,
        "putaran": {k: STATUS.get(k) for k in ("putaran_mulai", "halaman", "terakhir", "pesan")},
        "syarat": {"kategori": sorted(KATEGORI_FASHION), "min_perempuan_pct": MIN_PEREMPUAN_PCT,
                   "min_pengikut": MIN_PENGIKUT, "min_level": MIN_LEVEL},
    }


async def kabari_teratas(db: AsyncSession, n: int = 5) -> bool:
    from services.listing_health import _aman
    from services.telegram_notify import send_telegram_message
    hasil = await daftar(db, 0, n)
    if not hasil.get("items"):
        return False
    baris_teks = []
    for i, k in enumerate(hasil["items"], 1):
        alasan = f" · {', '.join(k['alasan'])}" if k["alasan"] else ""
        baris_teks.append(
            f"{i}. @{_aman(k['username'])}, skor {round(k['skor'])}, {k['follower_count']:,} pengikut, "
            f"{round(k['gender_pct'])}% perempuan{alasan}".replace(",", ".")
        )
    teks = (f"Kandidat kreator minggu ini ({hasil['lolos']} lolos dari {hasil['total_dipindai']} dipindai)\n\n"
            + "\n".join(baris_teks) + "\n\nDetail: Affiliate → Kandidat kreator. Undang lewat Seller Center.")
    return await send_telegram_message(teks, parse_mode="")
