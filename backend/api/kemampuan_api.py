from fastapi import APIRouter

from services.kemampuan_api import katalog

router = APIRouter(tags=["kemampuan-api"])


@router.get("/report/kemampuan-api")
async def kemampuan_api():
    return katalog()
