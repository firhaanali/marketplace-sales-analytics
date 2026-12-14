import asyncio
import json
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db, AsyncSessionLocal
from config.settings import settings
from config.logging_config import get_logger
from models.models import PipelineRun, PipelineRunStep
from services.pipeline import run_pipeline, run_reconcile, run_recalculate_profit

logger = get_logger(__name__)

router = APIRouter(prefix="/pipeline", tags=["pipeline"])

_MAX_PIPELINE_JOBS = 100


class _BoundedJobs(OrderedDict):
    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        super().move_to_end(key)
        while len(self) > _MAX_PIPELINE_JOBS:
            oldest_key = next(iter(self))
            super().__delitem__(oldest_key)


PIPELINE_JOBS: dict[str, dict] = _BoundedJobs()


def _berkas_upload(jalur: str) -> Path:
    """Hanya berkas di folder upload yang boleh diproses (audit U18): dulu jalur apa pun
    di server diterima dan dibaca sebagai Excel."""
    p = Path(jalur).resolve()
    if settings.UPLOAD_DIR.resolve() not in p.parents:
        raise HTTPException(400, "Berkas harus berasal dari unggahan.")
    if not p.exists():
        raise HTTPException(404, f"File tidak ditemukan: {p.name}")
    return p


class PipelineRequest(BaseModel):
    pesanan_filepath: str
    income_filepath: str
    marketplace: str = settings.DEFAULT_MARKETPLACE
    periode: str


class ReconcileRequest(BaseModel):
    income_filepath: str
    marketplace: str = settings.DEFAULT_MARKETPLACE


class RecalculateProfitRequest(BaseModel):
    bulan: str | None = None
    marketplace: str | None = None


@router.post("/run")
async def run(req: PipelineRequest, db: AsyncSession = Depends(get_db)):
    pesanan_path = _berkas_upload(req.pesanan_filepath)
    income_path = _berkas_upload(req.income_filepath)

    for p in [pesanan_path, income_path]:
        if not p.exists():
            raise HTTPException(404, f"File tidak ditemukan: {p.name}")

    job_id = str(uuid.uuid4())

    run_id = await _create_pipeline_run_record(
        db,
        job_id=job_id,
        run_type="upload",
        source="manual_upload",
        marketplace=req.marketplace,
        periode=req.periode,
        pesanan_path=pesanan_path,
        income_path=income_path,
    )

    logger.info(
        "Pipeline /run started  job_id=%s run_id=%d marketplace=%s periode=%s",
        job_id, run_id, req.marketplace, req.periode,
    )

    await _update_pipeline_run_status(
        db,
        run_id=run_id,
        status="running",
    )

    async def save_step_from_callback(step: dict):
        async with AsyncSessionLocal() as step_db:
            await _save_pipeline_step(
                step_db,
                run_id=run_id,
                step=step,
            )

    def on_step(step: dict):
        logger.debug("Pipeline step  run_id=%d  step=%s  status=%s", run_id, step.get("nama"), step.get("status"))
        asyncio.create_task(save_step_from_callback(step))

    try:
        result = await run_pipeline(
            db=db,
            pesanan_path=pesanan_path,
            income_path=income_path,
            marketplace=req.marketplace,
            periode=req.periode,
            on_step=on_step,
        )

        final_status = "success" if result.success else "error"
        logger.info(
            "Pipeline /run finished  job_id=%s run_id=%d status=%s errors=%d",
            job_id, run_id, final_status, len(result.errors),
        )

        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status=final_status,
            summary=result.summary,
            errors=result.errors,
        )

        return {
            "success": result.success,
            "run_id": run_id,
            "job_id": job_id,
            "steps": result.steps,
            "errors": result.errors,
            "summary": result.summary,
        }

    except Exception as e:
        msg = _compact_error(e)
        logger.error("Pipeline /run exception  job_id=%s run_id=%d  %s", job_id, run_id, msg, exc_info=True)

        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status="error",
            errors=[msg],
        )

        raise HTTPException(status_code=500, detail=msg)


@router.post("/run-async")
async def run_async(req: PipelineRequest):
    job_id = str(uuid.uuid4())

    pesanan_path = _berkas_upload(req.pesanan_filepath)
    income_path = _berkas_upload(req.income_filepath)

    for p in [pesanan_path, income_path]:
        if not p.exists():
            raise HTTPException(404, f"File tidak ditemukan: {p.name}")

    async with AsyncSessionLocal() as db:
        run_id = await _create_pipeline_run_record(
            db,
            job_id=job_id,
            run_type="upload",
            source="manual_upload",
            marketplace=req.marketplace,
            periode=req.periode,
            pesanan_path=pesanan_path,
            income_path=income_path,
        )

    PIPELINE_JOBS[job_id] = {
        "job_id": job_id,
        "run_id": run_id,
        "status": "queued",
        "steps": [],
        "errors": [],
        "summary": {},
        "result": None,
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "event_counter": 0,
    }

    logger.info(
        "Pipeline /run-async queued  job_id=%s run_id=%d marketplace=%s periode=%s",
        job_id, run_id, req.marketplace, req.periode,
    )

    asyncio.create_task(
        _run_pipeline_background(
            job_id=job_id,
            run_id=run_id,
            pesanan_path=pesanan_path,
            income_path=income_path,
            marketplace=req.marketplace,
            periode=req.periode,
        )
    )

    return {
        "job_id": job_id,
        "run_id": run_id,
        "status": "queued",
        "stream_url": f"/pipeline/jobs/{job_id}/stream",
    }


async def _run_pipeline_background(
    job_id: str,
    run_id: int,
    pesanan_path: Path,
    income_path: Path,
    marketplace: str,
    periode: str,
):
    job = PIPELINE_JOBS[job_id]
    job["status"] = "running"
    job["updated_at"] = _now_iso()
    job["event_counter"] += 1

    async with AsyncSessionLocal() as db:
        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status="running",
        )

    def on_step(step: dict):
        job["steps"].append(step)
        job["updated_at"] = _now_iso()
        job["event_counter"] += 1
        logger.debug("Pipeline async step  job_id=%s  step=%s  status=%s", job_id, step.get("nama"), step.get("status"))

        async def save_step():
            async with AsyncSessionLocal() as step_db:
                await _save_pipeline_step(
                    step_db,
                    run_id=run_id,
                    step=step,
                )

        asyncio.create_task(save_step())

    try:
        async with AsyncSessionLocal() as db:
            result = await run_pipeline(
                db=db,
                pesanan_path=pesanan_path,
                income_path=income_path,
                marketplace=marketplace,
                periode=periode,
                on_step=on_step,
            )

        final_status = "success" if result.success else "error"

        job["result"] = _compact_result(result)
        job["summary"] = result.summary
        job["errors"] = result.errors
        job["status"] = final_status
        job["updated_at"] = _now_iso()
        job["event_counter"] += 1

        logger.info(
            "Pipeline /run-async finished  job_id=%s run_id=%d status=%s errors=%d",
            job_id, run_id, final_status, len(result.errors),
        )

        async with AsyncSessionLocal() as db:
            await _update_pipeline_run_status(
                db,
                run_id=run_id,
                status=final_status,
                summary=result.summary,
                errors=result.errors,
            )

    except Exception as e:
        msg = _compact_error(e)
        logger.error("Pipeline /run-async exception  job_id=%s run_id=%d  %s", job_id, run_id, msg, exc_info=True)

        job["status"] = "error"
        job["errors"].append(msg)
        job["updated_at"] = _now_iso()
        job["event_counter"] += 1

        async with AsyncSessionLocal() as db:
            await _update_pipeline_run_status(
                db,
                run_id=run_id,
                status="error",
                errors=job["errors"],
            )


@router.get("/jobs/{job_id}")
async def get_pipeline_job(job_id: str):
    job = PIPELINE_JOBS.get(job_id)
    if job:
        return job

    async with AsyncSessionLocal() as db:
        job = await _load_job_from_db(db, job_id)

    if not job:
        raise HTTPException(404, "Job tidak ditemukan")

    return job


@router.get("/jobs/{job_id}/stream")
async def stream_pipeline_job(job_id: str):
    in_memory = job_id in PIPELINE_JOBS

    if not in_memory:
        async with AsyncSessionLocal() as db:
            db_job = await _load_job_from_db(db, job_id)
        if not db_job:
            raise HTTPException(404, "Job tidak ditemukan")

    async def event_generator():
        if in_memory:
            last_step_index = 0
            last_status = None

            while True:
                job = PIPELINE_JOBS.get(job_id)

                if not job:
                    yield _sse("error", {"message": "Job tidak ditemukan"})
                    break

                while last_step_index < len(job["steps"]):
                    step = job["steps"][last_step_index]
                    yield _sse("step", step)
                    last_step_index += 1

                if job["status"] != last_status:
                    last_status = job["status"]
                    yield _sse(
                        "status",
                        {
                            "job_id": job_id,
                            "run_id": job.get("run_id"),
                            "status": job["status"],
                            "summary": job.get("summary", {}),
                            "errors": job.get("errors", []),
                        },
                    )

                if job["status"] in ["success", "error"]:
                    yield _sse(
                        "done",
                        {
                            "job_id": job_id,
                            "run_id": job.get("run_id"),
                            "status": job["status"],
                            "result": job.get("result"),
                            "summary": job.get("summary", {}),
                            "errors": job.get("errors", []),
                        },
                    )
                    break

                await asyncio.sleep(0.5)

        else:
            MAX_POLLS = 120
            last_step_ids: set[int] = set()

            for _ in range(MAX_POLLS):
                async with AsyncSessionLocal() as db:
                    job = await _load_job_from_db(db, job_id)

                if not job:
                    yield _sse("error", {"message": "Job tidak ditemukan di database"})
                    return

                for step in job["steps"]:
                    if step.get("id") not in last_step_ids:
                        last_step_ids.add(step.get("id"))
                        yield _sse("step", step)

                yield _sse(
                    "status",
                    {
                        "job_id": job_id,
                        "run_id": job.get("run_id"),
                        "status": job["status"],
                        "summary": job.get("summary", {}),
                        "errors": job.get("errors", []),
                    },
                )

                if job["status"] in ["success", "error"]:
                    yield _sse(
                        "done",
                        {
                            "job_id": job_id,
                            "run_id": job.get("run_id"),
                            "status": job["status"],
                            "result": None,
                            "summary": job.get("summary", {}),
                            "errors": job.get("errors", []),
                        },
                    )
                    return

                await asyncio.sleep(1.0)

            yield _sse("error", {"message": "Timeout menunggu hasil pipeline dari database"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/reconcile")
async def reconcile(req: ReconcileRequest, db: AsyncSession = Depends(get_db)):
    income_path = _berkas_upload(req.income_filepath)

    if not income_path.exists():
        raise HTTPException(404, f"File tidak ditemukan: {income_path.name}")

    job_id = str(uuid.uuid4())

    run_id = await _create_pipeline_run_record(
        db,
        job_id=job_id,
        run_type="reconcile",
        source="manual_upload",
        marketplace=req.marketplace,
        periode=None,
        pesanan_path=None,
        income_path=income_path,
    )

    await _update_pipeline_run_status(
        db,
        run_id=run_id,
        status="running",
    )

    async def save_step_from_callback(step: dict):
        async with AsyncSessionLocal() as step_db:
            await _save_pipeline_step(
                step_db,
                run_id=run_id,
                step=step,
            )

    def on_step(step: dict):
        asyncio.create_task(save_step_from_callback(step))

    try:
        result = await run_reconcile(
            db=db,
            income_path=income_path,
            marketplace=req.marketplace,
        )

        if result.steps:
            for step in result.steps:
                await _save_pipeline_step(
                    db,
                    run_id=run_id,
                    step=step,
                )

        final_status = "success" if result.success else "error"

        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status=final_status,
            summary=result.summary,
            errors=result.errors,
        )

        return {
            "success": result.success,
            "run_id": run_id,
            "job_id": job_id,
            "steps": result.steps,
            "errors": result.errors,
            "summary": result.summary,
        }

    except Exception as e:
        msg = _compact_error(e)

        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status="error",
            errors=[msg],
        )

        raise HTTPException(status_code=500, detail=msg)


@router.post("/recalculate-profit")
async def recalculate_profit(
    req: RecalculateProfitRequest,
    db: AsyncSession = Depends(get_db),
):
    job_id = str(uuid.uuid4())

    run_id = await _create_pipeline_run_record(
        db,
        job_id=job_id,
        run_type="recalculate",
        source="manual",
        marketplace=req.marketplace or "all",
        periode=req.bulan,
        pesanan_path=None,
        income_path=None,
    )

    await _update_pipeline_run_status(db, run_id=run_id, status="running")

    try:
        result = await run_recalculate_profit(
            db=db,
            bulan=req.bulan,
            marketplace=req.marketplace,
        )

        if result.steps:
            for step in result.steps:
                await _save_pipeline_step(db, run_id=run_id, step=step)

        final_status = "success" if result.success else "error"

        await _update_pipeline_run_status(
            db,
            run_id=run_id,
            status=final_status,
            summary=result.summary,
            errors=result.errors,
        )

        return {
            "success": result.success,
            "run_id": run_id,
            "job_id": job_id,
            "steps": result.steps,
            "errors": result.errors,
            "summary": result.summary,
        }

    except Exception as e:
        msg = _compact_error(e)
        await _update_pipeline_run_status(db, run_id=run_id, status="error", errors=[msg])
        raise HTTPException(status_code=500, detail=msg)


async def _load_job_from_db(db: AsyncSession, job_id: str) -> dict | None:
    from sqlalchemy import select as sa_select

    run = (
        await db.execute(
            sa_select(PipelineRun).where(PipelineRun.job_id == job_id)
        )
    ).scalar_one_or_none()

    if not run:
        return None

    steps_rows = (
        await db.execute(
            sa_select(PipelineRunStep)
            .where(PipelineRunStep.run_id == run.id)
            .order_by(PipelineRunStep.id.asc())
        )
    ).scalars().all()

    steps = [
        {
            "id": s.id,
            "nama": s.nama,
            "status": s.status,
            "detail": s.detail,
            "progress": s.progress,
            "meta": s.meta_json or {},
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in steps_rows
    ]

    errors: list = run.errors_json or []
    if isinstance(errors, str):
        errors = [errors]

    return {
        "job_id": run.job_id,
        "run_id": run.id,
        "status": run.status,
        "steps": steps,
        "errors": errors,
        "summary": run.summary_json or {},
        "result": None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
        "event_counter": len(steps),
        "_source": "database",
    }


def _utcnow():
    return datetime.now(timezone.utc)


def _now_iso():
    return _utcnow().isoformat()


def _filename(path: Path | None):
    return path.name if path else None


async def _create_pipeline_run_record(
    db: AsyncSession,
    *,
    job_id: str,
    run_type: str,
    source: str,
    marketplace: str,
    periode: str | None,
    pesanan_path: Path | None = None,
    income_path: Path | None = None,
) -> int:
    row = PipelineRun(
        job_id=job_id,
        run_type=run_type,
        source=source,
        marketplace=marketplace,
        periode=periode,
        status="queued",
        pesanan_filepath=str(pesanan_path) if pesanan_path else None,
        income_filepath=str(income_path) if income_path else None,
        pesanan_filename=_filename(pesanan_path),
        income_filename=_filename(income_path),
        started_at=_utcnow(),
    )

    db.add(row)
    await db.commit()
    await db.refresh(row)

    return row.id


async def _save_pipeline_step(
    db: AsyncSession,
    *,
    run_id: int,
    step: dict,
):
    row = PipelineRunStep(
        run_id=run_id,
        nama=str(step.get("nama") or ""),
        status=str(step.get("status") or ""),
        detail=step.get("detail"),
        progress=step.get("progress"),
        meta_json=step.get("meta"),
    )

    db.add(row)
    await db.commit()


async def _update_pipeline_run_status(
    db: AsyncSession,
    run_id: int,
    status: str,
    result=None,
    summary: dict | None = None,
    steps: list | None = None,
    errors: list | None = None,
    error_message: str | None = None,
):
    row = await db.get(PipelineRun, run_id)

    if not row:
        return None

    row.status = status

    if status in ("success", "failed", "error"):
        row.finished_at = datetime.now(timezone.utc)

    if result is not None:
        summary = getattr(result, "summary", summary)
        steps = getattr(result, "steps", steps)
        errors = getattr(result, "errors", errors)

    if steps is not None:
        row.steps_json = steps

    if summary is not None:
        row.summary_json = summary

        row.total_transaksi = int(summary.get("total_transaksi") or 0)
        row.profit_terhitung = int(summary.get("profit_terhitung") or 0)
        row.pending_settlement = int(summary.get("pending_settlement") or 0)
        row.jumlah_fake_order = int(summary.get("jumlah_fake_order") or 0)
        row.jumlah_fake_item = int(summary.get("jumlah_fake_item") or 0)

        row.total_gmv_ads = float(
            summary.get("total_gmv_ads")
            or row.total_gmv_ads
            or 0
        )

        row.total_return_loss = float(
            summary.get("total_return_loss")
            or row.total_return_loss
            or 0
        )

    if errors:
        row.errors_json = errors
    elif error_message:
        row.errors_json = [error_message]
    elif status == "success":
        row.errors_json = []

    await db.commit()
    await db.refresh(row)

    return row


def _compact_result(result):
    return {
        "success": result.success,
        "steps": result.steps,
        "errors": result.errors,
        "summary": result.summary,
    }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _compact_error(e: Exception) -> str:
    msg = str(e)

    markers = [
        "\n[SQL:",
        " [SQL:",
        "\n[parameters:",
        " [parameters:",
    ]

    for marker in markers:
        if marker in msg:
            msg = msg.split(marker)[0]

    return msg[:1200]