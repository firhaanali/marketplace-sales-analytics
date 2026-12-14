"""Once-a-day markers that survive a redeploy (push_state), for heavy daily jobs.

An in-memory "already ran today" flag resets on every restart, so each deploy re-ran the Shopee full-year
history and the TikTok two-month settlement refresh — on a development day with ~25 deploys that kept the
Neon compute busy all day (26 Nov 2026). Read failures fall back to "not run yet" (the old behaviour).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger

logger = get_logger(__name__)


async def sudah_hari_ini(db: AsyncSession | None, kunci: str, hari: date) -> bool:
    if db is None:
        return False
    try:
        v = (await db.execute(text("select nilai from push_state where kunci = :k"), {"k": kunci})).scalar()
        return v == hari.isoformat()
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        logger.warning("Penanda harian %s tak terbaca: %s", kunci, str(e)[:120])
        return False


async def tandai(db: AsyncSession | None, kunci: str, hari: date) -> None:
    if db is None:
        return
    try:
        await db.execute(text(
            "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) "
            "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
            {"k": kunci, "v": hari.isoformat()})
        await db.commit()
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        logger.warning("Penanda harian %s gagal disimpan: %s", kunci, str(e)[:120])


async def sisa_detik(kunci: str, jam: float) -> int:
    from datetime import datetime, timezone
    from config.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            v = (await db.execute(text("select nilai from push_state where kunci = :k"),
                                  {"k": f"jadwal:{kunci}"})).scalar()
        if not v:
            return 0
        umur = (datetime.now(timezone.utc) - datetime.fromisoformat(v)).total_seconds()
        return max(0, int(jam * 3600 - umur))
    except Exception as e:  # noqa: BLE001
        logger.warning("Jadwal %s tak terbaca: %s", kunci, str(e)[:120])
        return 0


async def catat_jalan(kunci: str) -> None:
    from datetime import datetime, timezone
    from config.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text(
                "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) "
                "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"),
                {"k": f"jadwal:{kunci}", "v": datetime.now(timezone.utc).isoformat()})
            await db.commit()
    except Exception as e:  # noqa: BLE001
        logger.warning("Jadwal %s gagal dicatat: %s", kunci, str(e)[:120])


async def berkala(kunci: str, jam: float, kerja) -> None:
    """Run `kerja()` every `jam` hours, counting from its LAST run across restarts (not from each deploy).
    Marked before running: a deploy that kills a run mid-way does not make the next start repeat it."""
    import asyncio
    while True:
        sisa = await sisa_detik(kunci, jam)
        if sisa > 0:
            await asyncio.sleep(sisa)
            continue
        await catat_jalan(kunci)
        try:
            await kerja()
        except Exception as e:  # noqa: BLE001
            logger.warning("Jadwal %s gagal: %s", kunci, str(e)[:200])
        await asyncio.sleep(jam * 3600)
