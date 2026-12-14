from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from models.models import PipelineRun, PipelineRunStep

router = APIRouter(prefix="/pipeline-runs", tags=["pipeline-runs"])


@router.get("")
async def list_pipeline_runs(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    run_type: str | None = Query(None),
    status: str | None = Query(None),
    marketplace: str | None = Query(None),
    periode: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(PipelineRun).order_by(PipelineRun.created_at.desc())

    count_q = select(func.count(PipelineRun.id))

    if run_type:
        q = q.where(PipelineRun.run_type == run_type)
        count_q = count_q.where(PipelineRun.run_type == run_type)

    if status:
        q = q.where(PipelineRun.status == status)
        count_q = count_q.where(PipelineRun.status == status)

    if marketplace:
        q = q.where(PipelineRun.marketplace == marketplace)
        count_q = count_q.where(PipelineRun.marketplace == marketplace)

    if periode:
        q = q.where(PipelineRun.periode == periode)
        count_q = count_q.where(PipelineRun.periode == periode)

    total = (await db.execute(count_q)).scalar_one()

    rows = (
        await db.execute(
            q.limit(limit).offset(offset)
        )
    ).scalars().all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_run_row(row) for row in rows],
    }


@router.get("/{run_id}")
async def get_pipeline_run_detail(
    run_id: int,
    db: AsyncSession = Depends(get_db),
):
    run = (
        await db.execute(
            select(PipelineRun).where(PipelineRun.id == run_id)
        )
    ).scalar_one_or_none()

    if not run:
        raise HTTPException(status_code=404, detail="Pipeline run tidak ditemukan")

    steps = (
        await db.execute(
            select(PipelineRunStep)
            .where(PipelineRunStep.run_id == run_id)
            .order_by(PipelineRunStep.id.asc())
        )
    ).scalars().all()

    data = _run_row(run)
    data["steps"] = [_step_row(step) for step in steps]

    return data


def _run_row(row: PipelineRun) -> dict:
    return {
        "id": row.id,
        "job_id": row.job_id,
        "run_type": row.run_type,
        "source": row.source,
        "marketplace": row.marketplace,
        "periode": row.periode,
        "status": row.status,

        "pesanan_filename": row.pesanan_filename,
        "income_filename": row.income_filename,

        "total_transaksi": row.total_transaksi or 0,
        "profit_terhitung": row.profit_terhitung or 0,
        "pending_settlement": row.pending_settlement or 0,
        "jumlah_fake_order": row.jumlah_fake_order or 0,
        "jumlah_fake_item": row.jumlah_fake_item or 0,
        "total_gmv_ads": float(row.total_gmv_ads or 0),
        "total_return_loss": float(row.total_return_loss or 0),

        "summary": row.summary_json or {},
        "errors": row.errors_json or [],

        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _step_row(row: PipelineRunStep) -> dict:
    return {
        "id": row.id,
        "run_id": row.run_id,
        "nama": row.nama,
        "status": row.status,
        "detail": row.detail,
        "progress": row.progress,
        "meta": row.meta_json or {},
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }