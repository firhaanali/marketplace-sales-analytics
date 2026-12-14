from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from pathlib import Path
import shutil, uuid
from config.settings import settings
from config.logging_config import get_logger
from services.validator import validate_upload

logger = get_logger(__name__)

router = APIRouter(prefix="/upload", tags=["upload"])


@router.post("/pesanan")
async def upload_pesanan(
    file: UploadFile = File(...),
    marketplace: str = Form(default=settings.DEFAULT_MARKETPLACE),
):
    if marketplace not in settings.ALLOWED_MARKETPLACES:
        raise HTTPException(400, f"Marketplace '{marketplace}' belum didukung")

    filepath = _save_temp(file, prefix="pesanan")
    val = validate_upload(filepath, "pesanan", marketplace)
    if not val.valid:
        logger.warning("Upload pesanan validation failed  file=%s  errors=%s", file.filename, val.errors)
        filepath.unlink(missing_ok=True)
        raise HTTPException(422, detail=val.errors)

    logger.info("Upload pesanan OK  file=%s  saved=%s", file.filename, filepath.name)
    return {
        "status": "ok",
        "filepath": str(filepath),
        "filename": file.filename,
        "marketplace": marketplace,
    }


@router.post("/income")
async def upload_income(
    file: UploadFile = File(...),
    marketplace: str = Form(default=settings.DEFAULT_MARKETPLACE),
):
    if marketplace not in settings.ALLOWED_MARKETPLACES:
        raise HTTPException(400, f"Marketplace '{marketplace}' belum didukung")

    filepath = _save_temp(file, prefix="income")
    val = validate_upload(filepath, "income", marketplace)
    if not val.valid:
        logger.warning("Upload income validation failed  file=%s  errors=%s", file.filename, val.errors)
        filepath.unlink(missing_ok=True)
        raise HTTPException(422, detail=val.errors)

    logger.info("Upload income OK  file=%s  saved=%s", file.filename, filepath.name)
    return {
        "status": "ok",
        "filepath": str(filepath),
        "filename": file.filename,
        "marketplace": marketplace,
    }


@router.get("/template/hpp")
def download_template_hpp():
    path = settings.ASSETS_DIR / "template_hpp.xlsx"
    if not path.exists():
        raise HTTPException(404, "Template tidak ditemukan")
    return FileResponse(
        path,
        filename="template_hpp.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _save_temp(file: UploadFile, prefix: str) -> Path:
    suffix = Path(file.filename).suffix
    filename = f"{prefix}_{uuid.uuid4().hex}{suffix}"
    filepath = settings.UPLOAD_DIR / filename
    with filepath.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return filepath
