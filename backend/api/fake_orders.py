from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import select, delete, update
from pydantic import BaseModel
from config.database import get_db
from config.settings import settings
from models.models import FakeAccount, CleanSales, User
from deps.auth import require_role, get_client_ip
from services.audit_service import log_action
from services.profit_fact import bangun_ulang_pasangan

router = APIRouter(prefix="/master", tags=["master"])


class FakeAccountIn(BaseModel):
    pola_username: str
    keterangan:   str | None = None
    marketplace:  str = settings.DEFAULT_MARKETPLACE
    aktif:        bool = True


async def _full_rescan(db: AsyncSession) -> dict:
    async def _pasangan_fake() -> set[tuple[str, str]]:
        rows = (await db.execute(
            select(CleanSales.bulan, CleanSales.marketplace)
            .where(CleanSales.is_fake_order.is_(True)).distinct()
        )).all()
        return {(r.bulan, r.marketplace) for r in rows}

    # Bulan yang tanda fake-nya bisa berubah = yang punya fake sebelum ATAU sesudah
    # rescan; laporan laba bulan itu dibangun ulang (audit P1).
    sebelum = await _pasangan_fake()
    reset_result = await db.execute(
        update(CleanSales).values(is_fake_order=False)
    )
    total_reset = reset_result.rowcount

    fake_rows = (
        await db.execute(
            select(FakeAccount).where(FakeAccount.aktif == True)
        )
    ).scalars().all()

    if not fake_rows:
        await bangun_ulang_pasangan(db, sebelum)
        await db.commit()
        return {"marked": 0, "reset": total_reset, "patterns_applied": 0}

    total_marked = 0
    for fake in fake_rows:
        pola = fake.pola_username.strip()
        if not pola:
            continue

        # Pola berupa angka panjang → match user_id (dari API). Selain itu
        # match masked username (dari upload manual) via ILIKE.
        if pola.isdigit() and len(pola) >= 10:
            where_clause = [CleanSales.buyer_user_id == pola]
        else:
            where_clause = [CleanSales.buyer_username.ilike(pola)]
        if fake.marketplace and fake.marketplace != "all":
            where_clause.append(CleanSales.marketplace == fake.marketplace)

        result = await db.execute(
            update(CleanSales)
            .where(*where_clause)
            .values(is_fake_order=True)
        )
        total_marked += result.rowcount

    # Bridge: propagasi flag ke baris hasil API sync via buyer_user_id.
    from repositories.fake_account_repo import propagate_fake_by_user_id
    bridged = await propagate_fake_by_user_id(db)

    await bangun_ulang_pasangan(db, sebelum | await _pasangan_fake())
    await db.commit()
    return {
        "marked": total_marked,
        "bridged_via_user_id": bridged,
        "reset": total_reset,
        "patterns_applied": len(fake_rows),
    }


@router.get("/fake-accounts")
async def list_fake_accounts(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(FakeAccount).order_by(FakeAccount.marketplace, FakeAccount.pola_username)
    )).scalars().all()
    return [
        {
            "id":            r.id,
            "pola_username": r.pola_username,
            "keterangan":    r.keterangan,
            "marketplace":   r.marketplace,
            "aktif":         r.aktif,
        }
        for r in rows
    ]


# Fake account CRUD — superadmin only (data sensitif)
@router.post("/fake-accounts")
async def upsert_fake_account(
    body: FakeAccountIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    stmt = pg_insert(FakeAccount).values(**body.model_dump())
    stmt = stmt.on_conflict_do_update(
        constraint="uq_fake_account",
        set_={
            "keterangan": stmt.excluded.keterangan,
            "aktif":      stmt.excluded.aktif,
            "updated_at": stmt.excluded.updated_at,
        },
    )
    await db.execute(stmt)
    await log_action(db, user=current_user, action="UPSERT_FAKE_ACCOUNT",
                     resource_type="fake_account", resource_id=body.pola_username,
                     detail={"pola_username": body.pola_username, "marketplace": body.marketplace},
                     ip_address=get_client_ip(request))
    await db.commit()

    rescan = await _full_rescan(db)
    return {
        "status": "ok",
        "pola_username": body.pola_username,
        "rescan": rescan,
    }


@router.patch("/fake-accounts/{id}/toggle")
async def toggle_fake_account(
    id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    row = (await db.execute(select(FakeAccount).where(FakeAccount.id == id))).scalar_one_or_none()
    if not row:
        raise HTTPException(404, f"Akun fake ID {id} tidak ditemukan")

    new_aktif = not row.aktif
    await db.execute(
        update(FakeAccount)
        .where(FakeAccount.id == id)
        .values(aktif=new_aktif)
    )
    await log_action(db, user=current_user, action="TOGGLE_FAKE_ACCOUNT",
                     resource_type="fake_account", resource_id=str(id),
                     detail={"pola_username": row.pola_username, "aktif": new_aktif},
                     ip_address=get_client_ip(request))
    await db.commit()

    rescan = await _full_rescan(db)
    return {"status": "ok", "id": id, "aktif": new_aktif, "rescan": rescan}


@router.delete("/fake-accounts/{id}")
async def delete_fake_account(
    id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    row = (await db.execute(select(FakeAccount).where(FakeAccount.id == id))).scalar_one_or_none()
    if not row:
        raise HTTPException(404, f"Akun fake ID {id} tidak ditemukan")

    pola = row.pola_username
    await db.execute(delete(FakeAccount).where(FakeAccount.id == id))
    await log_action(db, user=current_user, action="DELETE_FAKE_ACCOUNT",
                     resource_type="fake_account", resource_id=str(id),
                     detail={"pola_username": pola},
                     ip_address=get_client_ip(request))
    await db.commit()

    rescan = await _full_rescan(db)
    return {"status": "ok", "deleted": id, "rescan": rescan}


@router.post("/fake-accounts/rescan")
async def rescan_fake_orders(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    result = await _full_rescan(db)
    await log_action(db, user=current_user, action="MANUAL_RESCAN",
                     resource_type="fake_account",
                     detail={"marked": result["marked"], "patterns": result["patterns_applied"]},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {
        "status": "ok",
        "patterns_applied": result["patterns_applied"],
        "orders_marked_fake": result["marked"],
        "orders_reset": result["reset"],
    }
