from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update, func
from pydantic import BaseModel
from datetime import date

from config.database import get_db
from models.models import RecurringExpense, ExpenseLog, User
from deps.auth import require_role, get_client_ip
from services.audit_service import log_action
from services.expense_recurring import generate_for_month as generate_expenses_for_month

router = APIRouter(prefix="/expenses", tags=["expenses"])

_staff_dep = Depends(require_role("superadmin", "staff"))

KATEGORI_VALID = {"gaji", "operasional", "lainnya"}


class RecurringExpenseIn(BaseModel):
    nama: str
    kategori: str = "operasional"
    nominal: float = 0
    tanggal_potong: int | None = None
    catatan: str | None = None
    aktif: bool = True
    dasar: str = "bulanan"              # bulanan | per_paket
    harga_pak: float | None = None
    isi_pak: int | None = None
    rusak_pct: float = 0
    qty_min: int | None = None
    qty_max: int | None = None


def _siapkan_per_paket(payload: dict) -> None:
    if payload.get("dasar") not in ("bulanan", "per_paket"):
        raise HTTPException(422, "dasar harus 'bulanan' atau 'per_paket'")
    if payload["dasar"] == "bulanan":
        for k in ("harga_pak", "isi_pak", "qty_min", "qty_max"):
            payload[k] = None
        payload["rusak_pct"] = 0
        return
    if not payload.get("harga_pak") or payload["harga_pak"] <= 0 or not payload.get("isi_pak") or payload["isi_pak"] <= 0:
        raise HTTPException(422, "Harga pak dan isi pak wajib lebih dari 0")
    if not 0 <= (payload.get("rusak_pct") or 0) <= 50:
        raise HTTPException(422, "Cadangan rusak harus 0 sampai 50%")
    if payload.get("qty_min") and payload.get("qty_max") and payload["qty_min"] > payload["qty_max"]:
        raise HTTPException(422, "Jumlah barang minimal tidak boleh lebih besar dari maksimal")
    payload["nominal"] = round(payload["harga_pak"] / payload["isi_pak"], 2)
    payload["tanggal_potong"] = None


class ExpenseLogIn(BaseModel):
    bulan: str
    nama: str
    kategori: str = "operasional"
    nominal: float
    tanggal: date | None = None
    catatan: str | None = None


@router.get("/recurring")
async def list_recurring(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(RecurringExpense).order_by(
                RecurringExpense.kategori,
                RecurringExpense.nama,
            )
        )
    ).scalars().all()

    return [_recurring_row(r) for r in rows]


@router.post("/recurring")
async def create_recurring(
    body: RecurringExpenseIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    payload = body.model_dump()
    payload["kategori"] = _normalize_kategori(payload["kategori"])
    _siapkan_per_paket(payload)

    _validate_nominal(payload["nominal"])
    _validate_tanggal_potong(payload.get("tanggal_potong"))

    r = RecurringExpense(**payload)
    db.add(r)
    await db.flush()
    await log_action(db, user=current_user, action="CREATE_RECURRING_EXPENSE",
                     resource_type="expense", resource_id=str(r.id),
                     detail={"nama": r.nama, "nominal": float(r.nominal)},
                     ip_address=get_client_ip(request))
    await db.commit()
    await db.refresh(r)

    return _recurring_row(r)


@router.put("/recurring/{id}")
async def update_recurring(
    id: int,
    body: RecurringExpenseIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    row = (
        await db.execute(
            select(RecurringExpense).where(RecurringExpense.id == id)
        )
    ).scalar_one_or_none()

    if not row:
        raise HTTPException(404, f"Recurring expense ID {id} tidak ditemukan")

    payload = body.model_dump()
    payload["kategori"] = _normalize_kategori(payload["kategori"])
    _siapkan_per_paket(payload)

    _validate_nominal(payload["nominal"])
    _validate_tanggal_potong(payload.get("tanggal_potong"))

    for k, v in payload.items():
        setattr(row, k, v)

    await log_action(db, user=current_user, action="UPDATE_RECURRING_EXPENSE",
                     resource_type="expense", resource_id=str(id),
                     detail={"nama": row.nama, "nominal": float(row.nominal)},
                     ip_address=get_client_ip(request))
    await db.commit()
    await db.refresh(row)

    return _recurring_row(row)


@router.patch("/recurring/{id}/toggle")
async def toggle_recurring(
    id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    row = (
        await db.execute(
            select(RecurringExpense).where(RecurringExpense.id == id)
        )
    ).scalar_one_or_none()

    if not row:
        raise HTTPException(404, f"Recurring expense ID {id} tidak ditemukan")

    new_status = not row.aktif

    await db.execute(
        update(RecurringExpense)
        .where(RecurringExpense.id == id)
        .values(aktif=new_status)
    )
    await log_action(db, user=current_user, action="TOGGLE_RECURRING_EXPENSE",
                     resource_type="expense", resource_id=str(id),
                     detail={"nama": row.nama, "aktif": new_status},
                     ip_address=get_client_ip(request))
    await db.commit()

    return {"status": "ok", "id": id, "aktif": new_status}


@router.delete("/recurring/{id}")
async def delete_recurring(
    id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    logs = (
        await db.execute(
            select(ExpenseLog).where(
                ExpenseLog.recurring_expense_id == id
            )
        )
    ).scalars().all()

    result = await db.execute(
        delete(RecurringExpense).where(RecurringExpense.id == id)
    )

    if result.rowcount == 0:
        await db.rollback()
        raise HTTPException(404, f"Recurring expense ID {id} tidak ditemukan")

    await log_action(db, user=current_user, action="DELETE_RECURRING_EXPENSE",
                     resource_type="expense", resource_id=str(id),
                     ip_address=get_client_ip(request))
    await db.commit()

    return {"status": "ok", "deleted": id, "logs_affected": len(logs)}


@router.post("/recurring/generate/{bulan}")
async def generate_for_month(
    bulan: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    """
    Auto-generate expense_logs dari semua recurring_expenses yang aktif
    untuk bulan tertentu.

    Catatan:
    - Untuk recurring, bulan mengikuti parameter URL.
    - Ini berbeda dengan input manual, karena input manual bulan mengikuti tanggal.
    - Idempoten: tidak akan duplikat jika sudah pernah di-generate.
    """
    _validate_bulan(bulan)
    return await generate_expenses_for_month(db, bulan, KATEGORI_VALID)


@router.get("/logs")
async def list_logs(
    bulan: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    q = select(ExpenseLog).order_by(
        ExpenseLog.bulan.desc(),
        ExpenseLog.kategori,
        ExpenseLog.nama,
    )

    if bulan:
        _validate_bulan(bulan)
        q = q.where(ExpenseLog.bulan == bulan)

    rows = (await db.execute(q)).scalars().all()

    return [_log_row(r) for r in rows]


@router.get("/logs/summary")
async def summary_logs(
    bulan: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    q = select(
        ExpenseLog.bulan,
        ExpenseLog.kategori,
        func.sum(ExpenseLog.nominal).label("total"),
        func.count(ExpenseLog.id).label("jumlah"),
    )

    if bulan:
        _validate_bulan(bulan)
        q = q.where(ExpenseLog.bulan == bulan)

    q = q.group_by(
        ExpenseLog.bulan,
        ExpenseLog.kategori,
    ).order_by(
        ExpenseLog.bulan.desc(),
        ExpenseLog.kategori,
    )

    rows = (await db.execute(q)).all()

    return [
        {
            "bulan": r.bulan,
            "kategori": r.kategori,
            "total": float(r.total or 0),
            "jumlah": int(r.jumlah or 0),
        }
        for r in rows
    ]


@router.post("/logs")
async def create_log(
    body: ExpenseLogIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    payload = body.model_dump()

    payload["kategori"] = _normalize_kategori(payload["kategori"])
    payload["bulan"] = _resolve_bulan_from_tanggal(
        bulan=payload["bulan"],
        tanggal=payload.get("tanggal"),
    )

    _validate_bulan(payload["bulan"])
    _validate_nominal(payload["nominal"])

    log = ExpenseLog(**payload, sumber="manual")
    db.add(log)
    await db.flush()
    await log_action(db, user=current_user, action="CREATE_EXPENSE_LOG",
                     resource_type="expense_log", resource_id=str(log.id),
                     detail={"nama": log.nama, "bulan": log.bulan, "nominal": float(log.nominal)},
                     ip_address=get_client_ip(request))
    await db.commit()
    await db.refresh(log)

    return _log_row(log)


@router.put("/logs/{id}")
async def update_log(
    id: int,
    body: ExpenseLogIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    """
    Update manual pengeluaran.

    Penting:
    - Jika tanggal diisi, bulan otomatis mengikuti tanggal.
    - Ini mencegah kasus dropdown Apr 2026 tapi tanggal Jan 2026
      tersimpan sebagai bulan April.
    """
    row = (
        await db.execute(
            select(ExpenseLog).where(ExpenseLog.id == id)
        )
    ).scalar_one_or_none()

    if not row:
        raise HTTPException(404, f"Log ID {id} tidak ditemukan")

    payload = body.model_dump()

    payload["kategori"] = _normalize_kategori(payload["kategori"])
    payload["bulan"] = _resolve_bulan_from_tanggal(
        bulan=payload["bulan"],
        tanggal=payload.get("tanggal"),
    )

    _validate_bulan(payload["bulan"])
    _validate_nominal(payload["nominal"])

    for k, v in payload.items():
        setattr(row, k, v)

    await log_action(db, user=current_user, action="UPDATE_EXPENSE_LOG",
                     resource_type="expense_log", resource_id=str(id),
                     detail={"nama": row.nama, "bulan": row.bulan, "nominal": float(row.nominal)},
                     ip_address=get_client_ip(request))
    await db.commit()
    await db.refresh(row)

    return _log_row(row)


@router.delete("/logs/{id}")
async def delete_log(
    id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = _staff_dep,
):
    result = await db.execute(
        delete(ExpenseLog).where(ExpenseLog.id == id)
    )

    if result.rowcount == 0:
        await db.rollback()
        raise HTTPException(404, f"Log ID {id} tidak ditemukan")

    await log_action(db, user=current_user, action="DELETE_EXPENSE_LOG",
                     resource_type="expense_log", resource_id=str(id),
                     ip_address=get_client_ip(request))
    await db.commit()

    return {"status": "ok", "deleted": id}


def _normalize_kategori(kategori: str) -> str:
    kategori_clean = str(kategori or "").strip().lower()

    if kategori_clean not in KATEGORI_VALID:
        raise HTTPException(
            status_code=400,
            detail=(
                "Kategori tidak valid. "
                f"Gunakan salah satu: {', '.join(sorted(KATEGORI_VALID))}"
            ),
        )

    return kategori_clean


def _validate_nominal(nominal: float):
    try:
        nominal_float = float(nominal)
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Nominal harus berupa angka.",
        )

    if nominal_float < 0:
        raise HTTPException(
            status_code=400,
            detail="Nominal tidak boleh negatif.",
        )


def _validate_tanggal_potong(tanggal_potong: int | None):
    if tanggal_potong is None:
        return

    if tanggal_potong < 1 or tanggal_potong > 31:
        raise HTTPException(
            status_code=400,
            detail="Tanggal potong harus berada di antara 1 sampai 31.",
        )


def _validate_bulan(bulan: str):
    try:
        year, month = map(int, str(bulan).split("-"))

        if year < 2000 or year > 2100:
            raise ValueError

        if month < 1 or month > 12:
            raise ValueError

    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Format bulan tidak valid. Gunakan format YYYY-MM, contoh 2026-01.",
        )


def _resolve_bulan_from_tanggal(
    bulan: str,
    tanggal: date | None,
) -> str:
    if tanggal:
        return tanggal.strftime("%Y-%m")

    return bulan


def _recurring_row(r: RecurringExpense) -> dict:
    return {
        "id": r.id,
        "nama": r.nama,
        "kategori": r.kategori,
        "nominal": float(r.nominal),
        "tanggal_potong": r.tanggal_potong,
        "catatan": r.catatan,
        "aktif": r.aktif,
        "dasar": r.dasar or "bulanan",
        "harga_pak": float(r.harga_pak) if r.harga_pak is not None else None,
        "isi_pak": r.isi_pak,
        "rusak_pct": float(r.rusak_pct or 0),
        "qty_min": r.qty_min,
        "qty_max": r.qty_max,
    }


def _log_row(r: ExpenseLog) -> dict:
    return {
        "id": r.id,
        "bulan": r.bulan,
        "nama": r.nama,
        "kategori": r.kategori,
        "nominal": float(r.nominal),
        "tanggal": r.tanggal.isoformat() if r.tanggal else None,
        "catatan": r.catatan,
        "sumber": r.sumber,
        "recurring_expense_id": r.recurring_expense_id,
    }