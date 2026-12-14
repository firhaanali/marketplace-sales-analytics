import calendar
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import ExpenseLog, RecurringExpense


def tanggal_potong(year: int, month: int, hari: int | None) -> date | None:
    """Tanggal potong dipotong ke hari terakhir bulan (31 → 28 di Februari)."""
    if not hari:
        return None
    return date(year, month, min(int(hari), calendar.monthrange(year, month)[1]))


def bulan_wib(now: datetime | None = None) -> str:
    now = now or datetime.now(ZoneInfo("Asia/Jakarta"))
    return f"{now.year:04d}-{now.month:02d}"


async def generate_for_month(db: AsyncSession, bulan: str, kategori_valid: set[str]) -> dict:
    year, month = map(int, bulan.split("-"))
    aktif = (await db.execute(
        select(RecurringExpense).where(RecurringExpense.aktif == True)  # noqa: E712
    )).scalars().all()
    # Per paket dihitung dari paket terkirim (services/biaya_kemasan.py), bukan nominal tetap.
    aktif = [r for r in aktif if (r.dasar or "bulanan") == "bulanan"]

    generated = skipped = 0
    for r in aktif:
        ada = (await db.execute(
            select(ExpenseLog.id).where(
                ExpenseLog.bulan == bulan, ExpenseLog.recurring_expense_id == r.id
            ).limit(1)
        )).scalar_one_or_none()
        if ada:
            skipped += 1
            continue
        kategori = str(r.kategori or "").strip().lower()
        db.add(ExpenseLog(
            bulan=bulan, nama=r.nama,
            kategori=kategori if kategori in kategori_valid else "operasional",
            nominal=r.nominal, tanggal=tanggal_potong(year, month, r.tanggal_potong),
            catatan=r.catatan, sumber="recurring", recurring_expense_id=r.id,
        ))
        generated += 1
    await db.commit()
    return {"status": "ok", "bulan": bulan, "generated": generated, "skipped": skipped}


async def ensure_month_generated(db: AsyncSession, bulan: str, kategori_valid: set[str]) -> dict | None:
    """Untuk penjadwal: isi bulan berjalan HANYA bila belum ada satu pun log recurring di bulan itu.

    Kalau user menghapus satu log hasil generate, log itu tidak dibuat ulang tiap jam —
    selama masih ada log recurring lain di bulan yang sama, bulan dianggap sudah diisi.
    """
    sudah = (await db.execute(
        select(func.count()).select_from(ExpenseLog).where(
            ExpenseLog.bulan == bulan, ExpenseLog.sumber == "recurring"
        )
    )).scalar() or 0
    if sudah:
        return None
    hasil = await generate_for_month(db, bulan, kategori_valid)
    return hasil if hasil["generated"] else None


def sudah_jatuh_tempo(now: datetime | None = None):
    """Kondisi SQL: log tanpa tanggal, atau yang tanggal potongnya sudah lewat (WIB).

    Gaji bertanggal 25 baru ikut laba mulai tanggal 25, jadi laba awal bulan tidak
    terpotong biaya yang belum dibayar.
    """
    hari_ini = (now or datetime.now(ZoneInfo("Asia/Jakarta"))).date()
    return or_(ExpenseLog.tanggal.is_(None), ExpenseLog.tanggal <= hari_ini)
