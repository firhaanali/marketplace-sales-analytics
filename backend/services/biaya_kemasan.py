"""Biaya kemasan per paket (pengeluaran rutin dasar='per_paket', mis. polymailer).

Satu paket = satu pesanan yang benar-benar KELUAR gudang di bulan itu (shipped_time, WIB), semua
marketplace, termasuk yang kemudian batal/retur dan pesanan palsu yang sempat dikirim: kantongnya
sudah terpakai. Jumlah barang per paket menentukan ukuran kemasan (qty_min..qty_max).
Biaya = paket x harga_pak / isi_pak x (1 + rusak_pct%) - rusak_pct menutup kantong sobek/salah
packing. Hasilnya satu log pengeluaran per (bulan, item) yang diperbarui tiap hari.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import ExpenseLog, RecurringExpense

SUMBER = "kemasan"


def biaya(jumlah_paket: int, harga_pak: float, isi_pak: int, rusak_pct: float) -> float:
    return round(jumlah_paket * (harga_pak / isi_pak) * (1 + (rusak_pct or 0) / 100))


def cocok(qty: int, qty_min: int | None, qty_max: int | None) -> bool:
    return (qty_min is None or qty >= qty_min) and (qty_max is None or qty <= qty_max)


async def paket_per_qty(db: AsyncSession, bulan: str) -> dict[int, int]:
    rows = (await db.execute(text("""
        SELECT qty, COUNT(*) AS n FROM (
            SELECT marketplace, order_id, SUM(quantity) AS qty
            FROM clean_sales
            WHERE shipped_time IS NOT NULL
              AND to_char(shipped_time AT TIME ZONE 'Asia/Jakarta', 'YYYY-MM') = :b
            GROUP BY marketplace, order_id
        ) p GROUP BY qty"""), {"b": bulan})).all()
    return {int(r.qty or 1): int(r.n) for r in rows}


async def perbarui_bulan(db: AsyncSession, bulan: str) -> list[dict]:
    items = (await db.execute(select(RecurringExpense).where(
        RecurringExpense.aktif == True, RecurringExpense.dasar == "per_paket"))).scalars().all()  # noqa: E712
    if not items:
        return []
    per_qty = await paket_per_qty(db, bulan)
    th, bl = map(int, bulan.split("-"))
    hari_ini = datetime.now(ZoneInfo("Asia/Jakarta")).date()
    tanggal = min(hari_ini, date(th, bl, calendar.monthrange(th, bl)[1]))
    hasil = []
    for it in items:
        n = sum(v for q, v in per_qty.items() if cocok(q, it.qty_min, it.qty_max))
        nominal = biaya(n, float(it.harga_pak or 0), int(it.isi_pak or 1), float(it.rusak_pct or 0))
        catatan = (f"{n} paket x Rp{float(it.harga_pak) / int(it.isi_pak):,.0f} + cadangan rusak "
                   f"{float(it.rusak_pct or 0):g}%").replace(",", ".")
        log = (await db.execute(select(ExpenseLog).where(
            ExpenseLog.bulan == bulan, ExpenseLog.recurring_expense_id == it.id))).scalar_one_or_none()
        if log is None:
            db.add(ExpenseLog(bulan=bulan, nama=it.nama, kategori=it.kategori or "operasional",
                              nominal=nominal, tanggal=tanggal, catatan=catatan, sumber=SUMBER,
                              recurring_expense_id=it.id))
        elif log.sumber == SUMBER:          # log yang diubah manual tidak ditimpa
            log.nominal, log.tanggal, log.catatan, log.nama = nominal, tanggal, catatan, it.nama
        hasil.append({"nama": it.nama, "paket": n, "nominal": nominal})
    await db.commit()
    return hasil
