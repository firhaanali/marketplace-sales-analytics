import logging
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_POLA_PATH = re.compile(r"^/[a-z0-9_\-/]{0,80}$")


def normalisasi_path(path: str | None) -> str | None:
    if not path:
        return None
    p = path.split("?", 1)[0].split("#", 1)[0].strip().lower()
    if len(p) > 1:
        p = p.rstrip("/")
    return p if _POLA_PATH.match(p) else None


async def catat(db: AsyncSession, path: str | None, username: str) -> bool:
    """Tambah satu kunjungan. Tidak pernah melempar — pencatatan tak boleh mengganggu halaman."""
    p = normalisasi_path(path)
    if not p:
        return False
    try:
        await db.execute(text("""
            INSERT INTO page_view_daily (tanggal, path, username, jumlah)
            VALUES ((now() AT TIME ZONE 'Asia/Jakarta')::date, :p, :u, 1)
            ON CONFLICT (tanggal, path, username) DO UPDATE SET jumlah = page_view_daily.jumlah + 1
        """), {"p": p, "u": username[:64]})
        await db.commit()
        return True
    except Exception as e:  # tabel belum ada (migrasi tertunda), dsb.
        await db.rollback()
        logger.debug("catat kunjungan gagal: %s", e)
        return False


async def ringkasan(db: AsyncSession, hari: int = 30) -> dict:
    hari = max(1, min(hari, 365))
    rows = (await db.execute(text("""
        SELECT path, SUM(jumlah)::int AS kunjungan, COUNT(DISTINCT tanggal)::int AS hari_dibuka,
               COUNT(DISTINCT username)::int AS pengguna, MAX(tanggal) AS terakhir
        FROM page_view_daily
        WHERE tanggal >= (now() AT TIME ZONE 'Asia/Jakarta')::date - CAST(:h AS integer)
        GROUP BY path ORDER BY kunjungan DESC
    """), {"h": hari})).mappings().all()
    sejak = (await db.execute(text("SELECT MIN(tanggal) FROM page_view_daily"))).scalar()
    return {
        "sejak": str(sejak) if sejak else None,
        "hari": hari,
        "halaman": [{**dict(r), "terakhir": str(r["terakhir"])} for r in rows],
    }
