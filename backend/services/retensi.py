"""Hapus log lama supaya database tetap kecil (batas paket gratis Supabase 500 MB)."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

HARI = 30

# Latest row per (marketplace, shop) is kept regardless of age: pages read it as "last sync".
_SYNC_LOG_LAMA = f"""
    FROM api_sync_log
    WHERE started_at < now() - interval '{HARI} days'
      AND id NOT IN (SELECT max(id) FROM api_sync_log GROUP BY marketplace, shop_id)"""
_BAYANGAN_LAMA = f"FROM stok_bayangan_run WHERE dibuat_at < now() - interval '{HARI} days'"

TABEL = {
    "api_sync_log": (f"SELECT count(*) {_SYNC_LOG_LAMA}", f"DELETE {_SYNC_LOG_LAMA}"),
    # stok_bayangan_beda rows go with their run (ON DELETE CASCADE).
    "stok_bayangan": (
        f"SELECT count(*) FROM stok_bayangan_beda WHERE run_id IN (SELECT id {_BAYANGAN_LAMA})",
        f"DELETE {_BAYANGAN_LAMA}",
    ),
}


async def pratinjau(db: AsyncSession) -> dict[str, int]:
    return {nama: int((await db.execute(text(hitung))).scalar() or 0) for nama, (hitung, _) in TABEL.items()}


async def bersihkan(db: AsyncSession, tabel: str | None = None) -> dict[str, int]:
    hasil = {}
    for nama, (_, hapus) in TABEL.items():
        if tabel and nama != tabel:
            continue
        hasil[nama] = (await db.execute(text(hapus))).rowcount
    await db.commit()
    return hasil
