from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import require_role
from services import supabase_usage
from config import profil

router = APIRouter(tags=["sistem"])


@router.get("/sistem/database/kuota", dependencies=[Depends(require_role("superadmin"))])
async def kuota_database(db: AsyncSession = Depends(get_db)):
    return await supabase_usage.ringkasan(db)


@router.post("/sistem/peringatan/uji", dependencies=[Depends(require_role("superadmin"))])
async def uji_peringatan():
    """Sends one test alert down every channel and reports each: email, push (superadmin devices), Telegram."""
    from services import warta
    return await warta.kirim_semua("Tes peringatan", f"Tes berhasil. Email dan notifikasi peringatan dari aplikasi {profil.NAMA_TOKO} sudah sampai.",
                                   url="/connections")


@router.get("/sistem/katalog/gambar", dependencies=[Depends(require_role("superadmin"))])
async def gambar_katalog(db: AsyncSession = Depends(get_db)):
    """How many catalog images still sit in the database as bytea vs in Supabase Storage."""
    from services import gambar_storage
    return await gambar_storage.ringkasan(db)


@router.post("/sistem/katalog/gambar/pindah", dependencies=[Depends(require_role("superadmin"))])
async def pindah_gambar_katalog(batas: int = Query(1, ge=1, le=200), db: AsyncSession = Depends(get_db)):
    """Writes to the prod DB (drops bytes after a verified upload): run batas=1 first and open `contoh.url`."""
    from services import gambar_storage
    return await gambar_storage.pindahkan(db, batas)


# Month of the paid time in WIB, the rule the manual upload always used; API syncs used the UTC month until
# 13 Dec 2026, so orders paid on the 1st before 07:00 WIB sat in the previous month. Lazada already used WIB.
_BULAN_WIB = "to_char(paid_time AT TIME ZONE 'Asia/Jakarta', 'YYYY-MM')"
_SALAH_BULAN = f"marketplace in ('tiktok', 'shopee') and paid_time is not null and bulan is distinct from {_BULAN_WIB}"


@router.get("/sistem/bulan-wib", dependencies=[Depends(require_role("superadmin"))])
async def pratinjau_bulan_wib(db: AsyncSession = Depends(get_db)):
    """Read only: which clean_sales rows would move month, grouped, with a few examples."""
    grup = (await db.execute(text(f"""
        select marketplace, bulan lama, {_BULAN_WIB} baru, count(*) baris, coalesce(sum(net_sales), 0) omzet
        from clean_sales where {_SALAH_BULAN} group by 1, 2, 3 order by 2, 1"""))).all()
    contoh = (await db.execute(text(f"""
        select order_id, marketplace, paid_time, bulan lama, {_BULAN_WIB} baru
        from clean_sales where {_SALAH_BULAN} order by paid_time limit 5"""))).all()
    return {"total": sum(g.baris for g in grup),
            "grup": [{"marketplace": g.marketplace, "lama": g.lama, "baru": g.baru, "baris": g.baris,
                      "omzet": float(g.omzet)} for g in grup],
            "contoh": [{"order_id": c.order_id, "marketplace": c.marketplace, "paid_time": c.paid_time.isoformat(),
                        "lama": c.lama, "baru": c.baru} for c in contoh]}


@router.post("/sistem/bulan-wib", dependencies=[Depends(require_role("superadmin"))])
# One call of 500 rows failed (13 Dec, cause not found) while batches of 20 all passed: keep calls small.
async def terapkan_bulan_wib(batas: int = Query(1, ge=1, le=50), db: AsyncSession = Depends(get_db)):
    """Writes to the prod DB: moves up to `batas` rows to their WIB month and rebuilds the profit report of both
    the old and the new month. Recomputable, so reversible by re-syncing; run batas=1 first and read it back."""
    from services.profit_fact import bangun_ulang_pasangan
    diubah = (await db.execute(text(f"""
        with target as (
            select order_item_key, bulan lama, {_BULAN_WIB} baru from clean_sales
            where {_SALAH_BULAN} order by paid_time, order_item_key limit :n)
        update clean_sales c set bulan = t.baru from target t where c.order_item_key = t.order_item_key
        returning c.order_id, c.marketplace, t.lama, t.baru"""), {"n": batas})).all()
    pasangan = {(r.lama, r.marketplace) for r in diubah} | {(r.baru, r.marketplace) for r in diubah}
    await bangun_ulang_pasangan(db, pasangan)
    await db.commit()
    sisa = (await db.execute(text(f"select count(*) from clean_sales where {_SALAH_BULAN}"))).scalar()
    return {"diubah": len(diubah), "sisa": sisa,
            "contoh": [{"order_id": r.order_id, "marketplace": r.marketplace, "lama": r.lama, "baru": r.baru}
                       for r in diubah[:5]],
            "laporan_dibangun_ulang": sorted(f"{mp} {b}" for b, mp in pasangan if b)}


@router.get("/sistem/database/ukuran", dependencies=[Depends(require_role("superadmin"))])
async def ukuran_database(db: AsyncSession = Depends(get_db)):
    total = (await db.execute(text("select pg_database_size(current_database())"))).scalar()
    tabel = (await db.execute(text("""
        select c.relname as tabel, pg_total_relation_size(c.oid) as total, pg_relation_size(c.oid) as data,
               coalesce(s.n_live_tup, 0) as baris
        from pg_class c join pg_namespace n on n.oid = c.relnamespace
        left join pg_stat_user_tables s on s.relid = c.oid
        where c.relkind in ('r', 'p') and n.nspname = 'public'
        order by pg_total_relation_size(c.oid) desc"""))).mappings().all()
    ekstensi = (await db.execute(text("select extname, extversion from pg_extension order by 1"))).all()
    versi = (await db.execute(text("show server_version"))).scalar()
    return {"total_mb": round(total / 1e6, 1), "versi_postgres": versi,
            "ekstensi": [f"{e} {v}" for e, v in ekstensi],
            "tabel": [{"tabel": t["tabel"], "total_mb": round(t["total"] / 1e6, 2), "data_mb": round(t["data"] / 1e6, 2),
                       "baris": int(t["baris"])} for t in tabel]}


@router.get("/sistem/database/retensi", dependencies=[Depends(require_role("superadmin"))])
async def pratinjau_retensi(db: AsyncSession = Depends(get_db)):
    from services import retensi
    return {"hari": retensi.HARI, "akan_dihapus": await retensi.pratinjau(db)}


@router.post("/sistem/database/retensi", dependencies=[Depends(require_role("superadmin"))])
async def jalankan_retensi(tabel: str | None = None, db: AsyncSession = Depends(get_db)):
    from services import retensi
    if tabel and tabel not in retensi.TABEL:
        raise HTTPException(status_code=422, detail=f"tabel harus salah satu: {', '.join(retensi.TABEL)}")
    return {"dihapus": await retensi.bersihkan(db, tabel)}


@router.get("/sistem/database/pembaca-teratas", dependencies=[Depends(require_role("superadmin"))])
async def pembaca_teratas(n: int = Query(30, ge=5, le=100), db: AsyncSession = Depends(get_db)):
    """Read only: what pulls the most out of the database since the statistics were last reset, to find egress
    (Supabase Free: 5 GB a month). Rows returned per statement is the proxy (Postgres does not count bytes sent);
    `kb_per_baris` estimates width from the tables the statement names. Query text is normalised ($1, $2)."""
    skema = (await db.execute(text(
        "select n.nspname from pg_extension e join pg_namespace n on n.oid = e.extnamespace "
        "where e.extname = 'pg_stat_statements'"))).scalar()
    if not skema:
        raise HTTPException(404, "pg_stat_statements tidak terpasang")
    reset = (await db.execute(text(f"select stats_reset from {skema}.pg_stat_statements_info"))).scalar()
    lebar = {r.relname: (r.byte / r.baris if r.baris else 0) for r in (await db.execute(text(
        "select c.relname, pg_relation_size(c.oid) byte, greatest(c.reltuples, 0) baris from pg_class c "
        "join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relkind = 'r'"))).all()}
    rows = (await db.execute(text(f"""
        select r.rolname peran, s.calls, s.rows, round(s.total_exec_time)::bigint ms,
               left(regexp_replace(s.query, '\\s+', ' ', 'g'), 500) q,
               right(regexp_replace(s.query, '\\s+', ' ', 'g'), 300) akhir
        from {skema}.pg_stat_statements s join pg_roles r on r.oid = s.userid
        where s.dbid = (select oid from pg_database where datname = current_database())
        order by s.rows desc limit :n"""), {"n": n})).all()

    def perkiraan_kb(q: str, baris: int) -> float | None:
        # Widest table named in FROM/JOIN: an upper bound for SELECT *, rough for narrower selects.
        import re
        nama = set(re.findall(r"\b(?:from|join)\s+\"?(\w+)\"?", q, flags=re.IGNORECASE))
        w = max((lebar.get(t, 0) for t in nama), default=0)
        return round(baris * w / 1024, 1) if w else None

    tabel = (await db.execute(text("""
        select relname, seq_scan, seq_tup_read, idx_scan, idx_tup_fetch, n_live_tup
        from pg_stat_user_tables order by seq_tup_read + coalesce(idx_tup_fetch, 0) desc limit 20"""))).all()
    return {
        "sejak": reset.isoformat() if reset else None,
        "statement": [{"peran": r.peran, "panggilan": r.calls, "baris": r.rows,
                       "baris_per_panggilan": round(r.rows / r.calls, 1) if r.calls else None,
                       "ms": r.ms, "kb_perkiraan": perkiraan_kb(r.q, r.rows), "query": r.q,
                       "akhir": r.akhir if len(r.q) >= 500 else None} for r in rows],
        "tabel": [{"tabel": t.relname, "seq_scan": t.seq_scan, "baris_dibaca_seq": t.seq_tup_read,
                   "idx_scan": t.idx_scan, "baris_diambil_idx": t.idx_tup_fetch, "baris_hidup": t.n_live_tup,
                   "kb_per_baris": round(lebar.get(t.relname, 0) / 1024, 2)} for t in tabel],
    }


@router.post("/sistem/pantau-api/periksa", dependencies=[Depends(require_role("superadmin"))])
async def periksa_api_marketplace(kirim: bool = Query(False), db: AsyncSession = Depends(get_db)):
    """Run the weekly API-list check now (services/pantau_api.py). Stores the lists; emails only with kirim=true."""
    from services.pantau_api import periksa
    r = await periksa(db, kirim=kirim)
    return {"galat": r["galat"], "terkirim": r["terkirim"],
            "perubahan": {mp: {"baru": len(d["baru"]), "hilang": len(d["hilang"]), "contoh": d["baru"][:5]}
                          for mp, d in r["perubahan"].items()}}
