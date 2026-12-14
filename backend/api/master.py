from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import select, delete, update, func, distinct
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel
from datetime import date, datetime, timedelta, timezone
import pandas as pd, io, os
from config.database import get_db
from config.logging_config import get_logger
from models.models import (MasterSKU, MasterHPPHistory, CleanSales, User, SKUAlias,
                           TikTokStockSnapshot, ShopeeStockSnapshot, LazadaStockSnapshot)
from deps.auth import get_current_user, require_role, get_client_ip
from services.audit_service import log_action
from services.key_helpers import (
    phone_key as canonical_phone_key,
    address_key as canonical_address_key,
    recipient_key as canonical_recipient_key,
)
from services.galat import pesan_galat
from config.settings import settings
from config import profil

logger = get_logger(__name__)

router = APIRouter(prefix="/master", tags=["master"])

ASSETS_DIR = os.path.join(os.path.dirname(__file__), "..", "assets")


async def _latest_hpp_by_sku(
    db: AsyncSession,
    seller_skus: list[str],
) -> dict[str, MasterHPPHistory]:
    if not seller_skus:
        return {}
    rows = (
        await db.execute(
            select(MasterHPPHistory)
            .where(MasterHPPHistory.seller_sku.in_(seller_skus))
            .order_by(
                MasterHPPHistory.seller_sku,
                MasterHPPHistory.berlaku_dari.desc(),
            )
        )
    ).scalars().all()
    latest: dict[str, MasterHPPHistory] = {}
    for r in rows:
        if r.seller_sku not in latest:
            latest[r.seller_sku] = r
    return latest


@router.get("/sku")
async def list_sku(
    limit:  int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    q:      str | None = Query(None, description="Cari seller_sku atau nama_produk"),
    db: AsyncSession = Depends(get_db),
):
    base_q = select(MasterSKU).order_by(MasterSKU.seller_sku)
    count_q = select(func.count(MasterSKU.seller_sku))

    if q:
        like = f"%{q}%"
        filter_ = (MasterSKU.seller_sku.ilike(like)) | (MasterSKU.nama_produk.ilike(like))
        base_q  = base_q.where(filter_)
        count_q = count_q.where(filter_)

    total = (await db.execute(count_q)).scalar_one()
    rows  = (await db.execute(base_q.limit(limit).offset(offset))).scalars().all()

    return {
        "total":  total,
        "limit":  limit,
        "offset": offset,
        "items": [
            {
                "seller_sku":  r.seller_sku,
                "nama_produk": r.nama_produk,
                "kategori":    r.kategori,
                "marketplace": r.marketplace,
                "status_aktif": r.status_aktif,
            }
            for r in rows
        ],
    }


class SKUIn(BaseModel):
    seller_sku: str
    nama_produk: str
    variasi: str | None = None
    kategori: str | None = None
    marketplace: str | None = None   # None = semua; 'tiktok' | 'shopee'

@router.post("/sku")
async def upsert_sku(
    body: SKUIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    stmt = pg_insert(MasterSKU).values(**body.model_dump())
    stmt = stmt.on_conflict_do_update(
        index_elements=["seller_sku"],
        set_={
            "nama_produk": stmt.excluded.nama_produk,
            "variasi":     stmt.excluded.variasi,
            "kategori":    stmt.excluded.kategori,
            "marketplace": stmt.excluded.marketplace,
        },
    )
    await db.execute(stmt)
    await log_action(db, user=current_user, action="UPSERT_SKU",
                     resource_type="sku", resource_id=body.seller_sku,
                     detail=body.model_dump(), ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "seller_sku": body.seller_sku}


class SKUEditIn(BaseModel):
    new_seller_sku: str
    nama_produk: str
    variasi: str | None = None
    kategori: str | None = None
    marketplace: str | None = None

@router.put("/sku/{seller_sku}")
async def edit_sku(
    seller_sku: str,
    body: SKUEditIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    existing = (await db.execute(
        select(MasterSKU).where(MasterSKU.seller_sku == seller_sku)
    )).scalar_one_or_none()
    if not existing:
        raise HTTPException(404, f"SKU '{seller_sku}' tidak ditemukan")

    new_sku = body.new_seller_sku.strip()
    sku_changed = new_sku != seller_sku

    if sku_changed:
        conflict = (await db.execute(
            select(MasterSKU).where(MasterSKU.seller_sku == new_sku)
        )).scalar_one_or_none()
        if conflict:
            raise HTTPException(409, f"SKU '{new_sku}' sudah ada di master. Gunakan nama lain.")

        new_row = MasterSKU(
            seller_sku=new_sku,
            nama_produk=body.nama_produk,
            variasi=body.variasi,
            kategori=body.kategori,
            marketplace=body.marketplace,
            status_aktif=existing.status_aktif,
        )
        db.add(new_row)
        await db.flush()

        hpp_result = await db.execute(
            update(MasterHPPHistory)
            .where(MasterHPPHistory.seller_sku == seller_sku)
            .values(seller_sku=new_sku)
        )
        hpp_moved = hpp_result.rowcount

        await db.execute(delete(MasterSKU).where(MasterSKU.seller_sku == seller_sku))
        await log_action(db, user=current_user, action="RENAME_SKU",
                         resource_type="sku", resource_id=seller_sku,
                         detail={"old_sku": seller_sku, "new_sku": new_sku, "hpp_moved": hpp_moved},
                         ip_address=get_client_ip(request))
        await db.commit()
        return {"status": "ok", "seller_sku": new_sku, "hpp_moved": hpp_moved, "renamed": True}
    else:
        await db.execute(
            update(MasterSKU)
            .where(MasterSKU.seller_sku == seller_sku)
            .values(
                nama_produk=body.nama_produk,
                variasi=body.variasi,
                kategori=body.kategori,
                marketplace=body.marketplace,
            )
        )
        await log_action(db, user=current_user, action="UPDATE_SKU",
                         resource_type="sku", resource_id=seller_sku,
                         detail=body.model_dump(), ip_address=get_client_ip(request))
        await db.commit()
        return {"status": "ok", "seller_sku": seller_sku, "renamed": False}


class SKUBatchSet(BaseModel):
    kategori: str | None = None
    marketplace: str | None = None
    status_aktif: bool | None = None

class SKUBatchIn(BaseModel):
    seller_skus: list[str]
    set: SKUBatchSet

@router.post("/sku/batch")
async def batch_update_sku(
    body: SKUBatchIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.seller_skus:
        raise HTTPException(422, "Tidak ada SKU yang dipilih")

    provided = body.set.model_fields_set
    set_fields: dict = {}
    if "kategori" in provided:
        set_fields["kategori"] = (body.set.kategori or "").strip() or None
    if "marketplace" in provided:
        set_fields["marketplace"] = (body.set.marketplace or "").strip() or None
    if "status_aktif" in provided:
        set_fields["status_aktif"] = body.set.status_aktif

    if not set_fields:
        raise HTTPException(422, "Tidak ada kolom yang diubah")

    result = await db.execute(
        update(MasterSKU)
        .where(MasterSKU.seller_sku.in_(body.seller_skus))
        .values(**set_fields)
    )
    await log_action(db, user=current_user, action="BATCH_UPDATE_SKU",
                     resource_type="sku", resource_id=f"{len(body.seller_skus)} sku",
                     detail={"count": len(body.seller_skus), "set": set_fields},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "updated": result.rowcount}


@router.get("/sku/from-sales")
async def sku_from_sales(
    q: str | None = Query(None, description="Filter by seller_sku"),
    marketplace: str | None = Query(None),
    limit: int = Query(30, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(
        distinct(CleanSales.seller_sku),
        CleanSales.marketplace,
    ).where(CleanSales.seller_sku.isnot(None))

    if q:
        stmt = stmt.where(CleanSales.seller_sku.ilike(f"%{q}%"))
    if marketplace:
        stmt = stmt.where(CleanSales.marketplace == marketplace)

    stmt = stmt.order_by(CleanSales.seller_sku).limit(limit)
    rows = (await db.execute(stmt)).all()

    return {
        "items": [{"seller_sku": r[0], "marketplace": r[1]} for r in rows],
        "total": len(rows),
    }


@router.delete("/sku/{seller_sku}")
async def delete_sku(
    seller_sku: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    hpp_rows = (await db.execute(
        select(MasterHPPHistory).where(MasterHPPHistory.seller_sku == seller_sku)
    )).scalars().all()

    if hpp_rows:
        raise HTTPException(
            status_code=409,
            detail={
                "message": f"SKU '{seller_sku}' masih memiliki {len(hpp_rows)} data HPP. Hapus semua HPP-nya terlebih dahulu.",
                "hpp_count": len(hpp_rows),
            }
        )

    result = await db.execute(delete(MasterSKU).where(MasterSKU.seller_sku == seller_sku))

    if result.rowcount == 0:
        await db.rollback()
        raise HTTPException(404, f"SKU '{seller_sku}' tidak ditemukan")

    await log_action(db, user=current_user, action="DELETE_SKU",
                     resource_type="sku", resource_id=seller_sku,
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "deleted": seller_sku}


async def _baca_terbatas(file: UploadFile) -> bytes:
    batas = settings.MAX_UPLOAD_MB * 1024 * 1024
    isi = await file.read(batas + 1)
    if len(isi) > batas:
        raise HTTPException(413, f"File terlalu besar (maks {settings.MAX_UPLOAD_MB} MB)")
    return isi


@router.post("/sku/upload")
async def upload_sku_template(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    content = await _baca_terbatas(file)
    try:
        df = pd.read_excel(io.BytesIO(content), header=3)
        df.columns = (
            df.columns.astype(str).str.strip().str.lower()
            .str.replace("*", "", regex=False).str.strip()
            .str.replace(" ", "_", regex=False)
        )
    except Exception as e:
        raise HTTPException(422, f"File tidak bisa dibaca: {pesan_galat(e)}")

    required = ["seller_sku", "nama_produk"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise HTTPException(422, detail={"message": "Kolom wajib tidak ada", "missing": missing})

    df = df.dropna(subset=["seller_sku", "nama_produk"])
    df = df[~df["seller_sku"].astype(str).str.contains("SKU persis seperti", case=False, na=False)]
    df = df[~df["nama_produk"].astype(str).str.contains("Nama lengkap produk", case=False, na=False)]

    errors: list[str] = []
    inserted = 0

    for idx, row in df.iterrows():
        try:
            seller_sku  = str(row["seller_sku"]).strip()
            nama_produk = str(row["nama_produk"]).strip()
            if not seller_sku or not nama_produk:
                continue

            kategori = None
            if "kategori" in df.columns:
                val = str(row.get("kategori", "")).strip()
                kategori = val if val and val.lower() != "nan" else None

            variasi = None
            if "variasi" in df.columns:
                val = str(row.get("variasi", "")).strip()
                variasi = val if val and val.lower() != "nan" else None

            status_aktif = True
            if "status_aktif" in df.columns:
                raw = str(row.get("status_aktif", "TRUE")).strip().upper()
                status_aktif = raw not in ("FALSE", "0", "TIDAK", "NO")

            stmt = pg_insert(MasterSKU).values(
                seller_sku=seller_sku, nama_produk=nama_produk,
                variasi=variasi, kategori=kategori, status_aktif=status_aktif,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["seller_sku"],
                set_={"nama_produk": stmt.excluded.nama_produk,
                      "variasi": stmt.excluded.variasi,
                      "kategori": stmt.excluded.kategori,
                      "status_aktif": stmt.excluded.status_aktif},
            )
            await db.execute(stmt)
            inserted += 1
        except Exception as e:
            errors.append(f"Baris Excel {idx + 5} ({row.get('seller_sku')}): {e}")

    await db.commit()
    return {"status": "ok", "inserted": inserted, "errors": errors}


@router.get("/sku/template")
async def download_sku_template():
    path = os.path.normpath(os.path.join(ASSETS_DIR, "template_sku.xlsx"))
    if not os.path.exists(path):
        raise HTTPException(404, "Template SKU tidak ditemukan di server")
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="template_sku.xlsx",
    )


@router.get("/sku/export")
async def export_sku(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(MasterSKU).order_by(MasterSKU.seller_sku)
    )).scalars().all()

    data = [
        {
            "seller_sku":   r.seller_sku,
            "nama_produk":  r.nama_produk,
            "variasi":      r.variasi or "",
            "kategori":     r.kategori or "",
            "status_aktif": r.status_aktif,
        }
        for r in rows
    ]
    df = pd.DataFrame(data) if data else pd.DataFrame(
        columns=["seller_sku", "nama_produk", "variasi", "kategori", "status_aktif"]
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        info = pd.DataFrame([
            [f"Export Master SKU: {profil.NAMA_TOKO} Analytics"],
            ["Impor kembali via Master Data > Import SKU xlsx"],
            ["Jangan ubah nama kolom di baris 4"],
        ])
        info.to_excel(writer, sheet_name="Master SKU", index=False, header=False, startrow=0)
        df.to_excel(writer, sheet_name="Master SKU", index=False, startrow=3)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=master_sku_export.xlsx"},
    )


@router.get("/hpp")
async def list_hpp(
    limit:  int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    q:      str | None = Query(None, description="Cari seller_sku"),
    db: AsyncSession = Depends(get_db),
):
    # Join nama_produk dari master_sku supaya grouping di UI by produk (bukan
    # prefix seller_sku yg bikin "Set"/"Tun" muncul terpisah dari produknya).
    base_q = (
        select(MasterHPPHistory, MasterSKU.nama_produk)
        .outerjoin(MasterSKU, MasterSKU.seller_sku == MasterHPPHistory.seller_sku)
        .order_by(
            MasterHPPHistory.seller_sku,
            MasterHPPHistory.berlaku_dari.desc(),
        )
    )
    count_q = select(func.count(MasterHPPHistory.id))

    if q:
        like = f"%{q}%"
        base_q = base_q.where(
            MasterHPPHistory.seller_sku.ilike(like) | MasterSKU.nama_produk.ilike(like)
        )
        count_q = (
            count_q.outerjoin(MasterSKU, MasterSKU.seller_sku == MasterHPPHistory.seller_sku)
            .where(MasterHPPHistory.seller_sku.ilike(like) | MasterSKU.nama_produk.ilike(like))
        )

    total = (await db.execute(count_q)).scalar_one()
    rows  = (await db.execute(base_q.limit(limit).offset(offset))).all()

    return {
        "total":  total,
        "limit":  limit,
        "offset": offset,
        "items": [
            {
                "seller_sku":  r.MasterHPPHistory.seller_sku,
                "nama_produk": r.nama_produk,
                "hpp":         float(r.MasterHPPHistory.hpp),
                "berlaku_dari": str(r.MasterHPPHistory.berlaku_dari),
                "catatan":     r.MasterHPPHistory.catatan,
            }
            for r in rows
        ],
    }


class HPPIn(BaseModel):
    seller_sku: str
    hpp: float
    berlaku_dari: date
    catatan: str | None = None
    dibuat_oleh: str | None = None


async def _sku_terdaftar(db: AsyncSession, skus) -> set[str]:
    """master_hpp_history.seller_sku references master_sku: an unknown SKU raises a foreign-key
    error, which surfaced as a bare 500 (and, mid-upload, aborted every later row).
    A SKU that so far only appears in orders is registered from its order first (new listings sell
    before anyone adds them to Master SKU)."""
    from services.sku_baru import daftarkan_dari_pesanan
    await daftarkan_dari_pesanan(db, skus)
    rows = await db.execute(select(MasterSKU.seller_sku).where(MasterSKU.seller_sku.in_(list(skus))))
    return {r[0] for r in rows}

@router.post("/hpp")
async def upsert_hpp(
    body: HPPIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if body.seller_sku not in await _sku_terdaftar(db, [body.seller_sku]):
        raise HTTPException(400, f"SKU '{body.seller_sku}' belum ada di Master SKU. Tambahkan SKU-nya dulu.")
    stmt = pg_insert(MasterHPPHistory).values(**body.model_dump())
    stmt = stmt.on_conflict_do_update(
        constraint="uq_hpp_sku_tanggal",
        set_={"hpp": stmt.excluded.hpp, "catatan": stmt.excluded.catatan},
    )
    await db.execute(stmt)
    await log_action(db, user=current_user, action="UPSERT_HPP",
                     resource_type="hpp", resource_id=f"{body.seller_sku}|{body.berlaku_dari}",
                     detail={"seller_sku": body.seller_sku, "hpp": body.hpp,
                             "berlaku_dari": str(body.berlaku_dari)},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok"}


class HPPBatchItem(BaseModel):
    seller_sku: str
    berlaku_dari: date

class HPPBatchSet(BaseModel):
    berlaku_dari: date | None = None
    hpp: float | None = None
    catatan: str | None = None

class HPPBatchIn(BaseModel):
    items: list[HPPBatchItem]
    set: HPPBatchSet

@router.post("/hpp/batch")
async def batch_update_hpp(
    body: HPPBatchIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.items:
        raise HTTPException(422, "Tidak ada baris HPP yang dipilih")

    provided = body.set.model_fields_set
    set_fields: dict = {}
    if "berlaku_dari" in provided and body.set.berlaku_dari is not None:
        set_fields["berlaku_dari"] = body.set.berlaku_dari
    if "hpp" in provided and body.set.hpp is not None:
        set_fields["hpp"] = body.set.hpp
    if "catatan" in provided:
        set_fields["catatan"] = (body.set.catatan or "").strip() or None

    if not set_fields:
        raise HTTPException(422, "Tidak ada kolom yang diubah")

    updated = 0
    errors: list[str] = []
    new_tgl = set_fields.get("berlaku_dari")

    for it in body.items:
        try:
            # Savepoint per baris: kalau ubah berlaku_dari bentrok constraint
            # uq_hpp_sku_tanggal (SKU sudah punya HPP di tanggal itu), baris itu
            # di-skip tanpa membatalkan baris lain.
            async with db.begin_nested():
                res = await db.execute(
                    update(MasterHPPHistory)
                    .where(
                        MasterHPPHistory.seller_sku == it.seller_sku,
                        MasterHPPHistory.berlaku_dari == it.berlaku_dari,
                    )
                    .values(**set_fields)
                )
                if res.rowcount == 0:
                    errors.append(f"{it.seller_sku} ({it.berlaku_dari}): tidak ditemukan")
                else:
                    updated += res.rowcount
        except IntegrityError:
            errors.append(
                f"{it.seller_sku}: sudah ada HPP di tanggal {new_tgl}, dilewati"
            )

    await log_action(db, user=current_user, action="BATCH_UPDATE_HPP",
                     resource_type="hpp", resource_id=f"{len(body.items)} baris",
                     detail={"count": len(body.items), "set": {k: str(v) for k, v in set_fields.items()}},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "updated": updated, "errors": errors}


@router.get("/hpp/current/{seller_sku}")
async def get_hpp_current(seller_sku: str, db: AsyncSession = Depends(get_db)):
    row = (
        await db.execute(
            select(MasterHPPHistory)
            .where(MasterHPPHistory.seller_sku == seller_sku)
            .order_by(MasterHPPHistory.berlaku_dari.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if not row:
        raise HTTPException(404, f"Tidak ada HPP untuk SKU '{seller_sku}'")
    return {
        "seller_sku":   row.seller_sku,
        "hpp":          float(row.hpp),
        "berlaku_dari": str(row.berlaku_dari),
        "catatan":      row.catatan,
    }


@router.get("/sku/search-hpp")
async def search_sku_with_hpp(
    q: str = Query("", description="Cari nama produk atau seller_sku"),
    limit: int = Query(20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    like = f"%{q}%"
    skus = (
        await db.execute(
            select(MasterSKU)
            .where(
                (MasterSKU.seller_sku.ilike(like)) |
                (MasterSKU.nama_produk.ilike(like))
            )
            .where(MasterSKU.status_aktif == True)
            .order_by(MasterSKU.nama_produk)
            .limit(limit)
        )
    ).scalars().all()

    latest_hpp = await _latest_hpp_by_sku(db, [s.seller_sku for s in skus])

    result = [
        {
            "seller_sku":  sku.seller_sku,
            "nama_produk": sku.nama_produk,
            "variasi":     sku.variasi,
            "hpp":         float(latest_hpp[sku.seller_sku].hpp) if sku.seller_sku in latest_hpp else None,
            "hpp_berlaku": str(latest_hpp[sku.seller_sku].berlaku_dari) if sku.seller_sku in latest_hpp else None,
        }
        for sku in skus
    ]

    return {"items": result, "total": len(result)}


@router.get("/sku/search-product")
async def search_product_names(
    q: str = Query("", description="Cari nama produk"),
    limit: int = Query(15, ge=1, le=30),
    db: AsyncSession = Depends(get_db),
):
    like = f"%{q}%"
    rows = (
        await db.execute(
            select(MasterSKU.nama_produk)
            .where(MasterSKU.nama_produk.ilike(like))
            .where(MasterSKU.status_aktif == True)
            .distinct()
            .order_by(MasterSKU.nama_produk)
            .limit(limit)
        )
    ).scalars().all()
    return {"items": list(rows)}


@router.get("/sku/by-product")
async def get_skus_by_product(
    nama_produk: str = Query(..., description="Nama produk untuk mengambil semua SKU-nya"),
    db: AsyncSession = Depends(get_db),
):
    skus = (
        await db.execute(
            select(MasterSKU)
            .where(MasterSKU.nama_produk == nama_produk)
            .where(MasterSKU.status_aktif == True)
            .order_by(MasterSKU.seller_sku)
        )
    ).scalars().all()

    latest_hpp = await _latest_hpp_by_sku(db, [s.seller_sku for s in skus])

    result = [
        {
            "seller_sku":  sku.seller_sku,
            "nama_produk": sku.nama_produk,
            "variasi":     sku.variasi,
            "hpp":         float(latest_hpp[sku.seller_sku].hpp) if sku.seller_sku in latest_hpp else None,
            "hpp_berlaku": str(latest_hpp[sku.seller_sku].berlaku_dari) if sku.seller_sku in latest_hpp else None,
        }
        for sku in skus
    ]
    return {"items": result, "total": len(result)}


@router.delete("/hpp/{seller_sku}/{berlaku_dari}")
async def delete_hpp(
    seller_sku: str,
    berlaku_dari: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    try:
        tgl = date.fromisoformat(berlaku_dari)
    except ValueError:
        raise HTTPException(400, "Format berlaku_dari harus YYYY-MM-DD")

    result = await db.execute(
        delete(MasterHPPHistory).where(
            MasterHPPHistory.seller_sku == seller_sku,
            MasterHPPHistory.berlaku_dari == tgl,
        )
    )

    if result.rowcount == 0:
        await db.rollback()
        raise HTTPException(404, f"HPP '{seller_sku}' berlaku {berlaku_dari} tidak ditemukan")

    await log_action(db, user=current_user, action="DELETE_HPP",
                     resource_type="hpp", resource_id=f"{seller_sku}|{berlaku_dari}",
                     detail={"seller_sku": seller_sku, "berlaku_dari": berlaku_dari},
                     ip_address=get_client_ip(request))
    await db.commit()
    return {"status": "ok", "deleted": {"seller_sku": seller_sku, "berlaku_dari": berlaku_dari}}


@router.post("/hpp/upload")
async def upload_hpp_template(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    content = await _baca_terbatas(file)
    try:
        df = pd.read_excel(io.BytesIO(content), header=3)
        df.columns = (
            df.columns.astype(str).str.strip().str.lower()
            .str.replace("*", "", regex=False).str.strip()
            .str.replace(" ", "_", regex=False)
        )
    except Exception as e:
        raise HTTPException(422, f"File tidak bisa dibaca: {pesan_galat(e)}")

    required = ["seller_sku", "hpp", "berlaku_dari"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise HTTPException(422, detail={"message": "Kolom wajib tidak ada", "missing": missing,
                                         "columns_found": list(df.columns)})

    df = df.dropna(subset=["seller_sku", "hpp", "berlaku_dari"])
    df = df[~df["seller_sku"].astype(str).str.contains("SKU persis seperti", case=False, na=False)]
    df = df[~df["hpp"].astype(str).str.contains("Harga Pokok", case=False, na=False)]

    errors: list[str] = []
    inserted = 0
    terdaftar = await _sku_terdaftar(db, {str(s).strip() for s in df["seller_sku"]})

    for idx, row in df.iterrows():
        try:
            seller_sku   = str(row["seller_sku"]).strip()
            if seller_sku not in terdaftar:
                errors.append(f"Baris Excel {idx + 5} ({seller_sku}): belum ada di Master SKU")
                continue
            raw_hpp      = str(row["hpp"]).replace(".", "").replace(",", ".").strip()
            hpp_value    = float(raw_hpp)
            berlaku_dari = pd.to_datetime(row["berlaku_dari"]).date()

            catatan = None
            if "catatan" in df.columns:
                val = str(row.get("catatan", "")).strip()
                catatan = val if val and val.lower() != "nan" else None

            dibuat_oleh = None
            if "dibuat_oleh" in df.columns:
                val = str(row.get("dibuat_oleh", "")).strip()
                dibuat_oleh = val if val and val.lower() != "nan" else None

            body = HPPIn(seller_sku=seller_sku, hpp=hpp_value,
                         berlaku_dari=berlaku_dari, catatan=catatan, dibuat_oleh=dibuat_oleh)
            stmt = pg_insert(MasterHPPHistory).values(**body.model_dump())
            stmt = stmt.on_conflict_do_update(
                constraint="uq_hpp_sku_tanggal",
                set_={"hpp": stmt.excluded.hpp, "catatan": stmt.excluded.catatan},
            )
            await db.execute(stmt)
            inserted += 1
        except Exception as e:
            errors.append(f"Baris Excel {idx + 5} ({row.get('seller_sku')}): {e}")

    await db.commit()
    return {"status": "ok", "inserted": inserted, "errors": errors}

@router.get("/hpp/export")
async def export_hpp(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(
        select(MasterHPPHistory).order_by(
            MasterHPPHistory.seller_sku,
            MasterHPPHistory.berlaku_dari.desc(),
        )
    )).scalars().all()

    data = [
        {
            "seller_sku":   r.seller_sku,
            "hpp":          float(r.hpp),
            "berlaku_dari": str(r.berlaku_dari),
            "catatan":      r.catatan or "",
            "dibuat_oleh":  r.dibuat_oleh or "",
        }
        for r in rows
    ]
    df = pd.DataFrame(data) if data else pd.DataFrame(
        columns=["seller_sku", "hpp", "berlaku_dari", "catatan", "dibuat_oleh"]
    )

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        info = pd.DataFrame([
            [f"Export Master HPP: {profil.NAMA_TOKO} Analytics"],
            ["Impor kembali via Master Data > Import HPP xlsx"],
            ["Jangan ubah nama kolom di baris 4. Format berlaku_dari: YYYY-MM-DD"],
        ])
        info.to_excel(writer, sheet_name="Master HPP", index=False, header=False, startrow=0)
        df.to_excel(writer, sheet_name="Master HPP", index=False, startrow=3)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=master_hpp_export.xlsx"},
    )


@router.post("/rehash-keys")
async def rehash_keys(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin")),
):
    """Hitung ulang address_key / phone_key / recipient_key di seluruh clean_sales.

    Idempotent: aman dijalankan berulang. Batched 500 row supaya tidak hold
    transaksi lama. Per batch log progress agar bisa dipantau.
    """
    BATCH = 500

    total_rows = (await db.execute(
        select(func.count(CleanSales.order_item_key))
    )).scalar_one()

    if total_rows == 0:
        return {"status": "ok", "scanned": 0, "updated": 0, "message": "clean_sales kosong"}

    logger.info("rehash_keys mulai: total_rows=%d batch=%d", total_rows, BATCH)

    total_scanned = 0
    total_updated = 0
    offset = 0

    while True:
        rows = (await db.execute(
            select(
                CleanSales.order_item_key,
                CleanSales.country,
                CleanSales.province,
                CleanSales.city,
                CleanSales.district,
                CleanSales.village,
                CleanSales.detail_address,
                CleanSales.additional_address_info,
                CleanSales.recipient_phone,
                CleanSales.recipient_name,
                CleanSales.address_key,
                CleanSales.phone_key,
                CleanSales.recipient_key,
            )
            .order_by(CleanSales.order_item_key)
            .limit(BATCH)
            .offset(offset)
        )).all()

        if not rows:
            break

        batch_updates = 0
        for r in rows:
            total_scanned += 1
            new_address = canonical_address_key(
                country=r.country,
                province=r.province,
                city=r.city,
                district=r.district,
                village=r.village,
                detail_address=r.detail_address,
                additional=r.additional_address_info,
            )
            new_phone = canonical_phone_key(r.recipient_phone)
            new_recipient = canonical_recipient_key(r.recipient_name)

            if (
                new_address != r.address_key
                or new_phone != r.phone_key
                or new_recipient != r.recipient_key
            ):
                await db.execute(
                    update(CleanSales)
                    .where(CleanSales.order_item_key == r.order_item_key)
                    .values(
                        address_key=new_address,
                        phone_key=new_phone,
                        recipient_key=new_recipient,
                    )
                )
                batch_updates += 1

        await db.commit()
        total_updated += batch_updates
        logger.info(
            "rehash_keys batch: offset=%d scanned=%d updated=%d (cumulative %d/%d)",
            offset, len(rows), batch_updates, total_scanned, total_rows,
        )

        offset += BATCH
        if len(rows) < BATCH:
            break

    await log_action(
        db,
        user=current_user,
        action="REHASH_KEYS",
        resource_type="clean_sales",
        detail={"scanned": total_scanned, "updated": total_updated},
        ip_address=get_client_ip(request),
    )
    await db.commit()

    logger.info(
        "rehash_keys selesai: scanned=%d updated=%d", total_scanned, total_updated,
    )

    return {
        "status": "ok",
        "scanned": total_scanned,
        "updated": total_updated,
    }


def _similarity_score(a: str, b: str) -> float:
    import re
    if not a or not b:
        return 0.0
    def tokens(s: str) -> set[str]:
        parts = re.split(r"[-_\s]+", s.lower())
        return {p for p in parts if len(p) > 1}
    set_a = tokens(a)
    set_b = tokens(b)
    if not set_a or not set_b:
        return 0.0
    inter = set_a & set_b
    union = set_a | set_b
    return round(len(inter) / len(union) * 100, 2)


# Ejaan yang berbeda untuk hal yang SAMA. Dikumpulkan dari katalog nyata:
# Lazada menulis "Int: Standar" untuk "Standar", "One size" untuk "All Size",
# dan menambahkan jenis pakaian di depan ("Rok Hebe" untuk "Hebe").
_SAMA_SAJA = (
    ("int: ", ""), ("int:", ""),
    ("one size", "allsize"), ("onesize", "allsize"), ("all size", "allsize"),
)
_AWALAN_JENIS = ("rok ", "tunik ", "tun ", "set ", "oneset ", "dress ",
                 "blouse ", "atasan ", "celana ", "outer ", "kemeja ")


def _sku_normal(sku: str) -> str:
    """Bentuk SKU yang mengabaikan perbedaan ejaan yang tidak berarti.

    "Edelweis-Broken White-Int: Standar" dan "Edelweis-Broken White-Standar"
    adalah SKU yang sama ditulis dua cara. Kemiripan token saja memberi nilai
    23-29% untuk pasangan seperti itu — serendah pasangan yang betul-betul
    beda produk — sehingga yang benar dan yang salah tidak bisa dibedakan
    dari angkanya.
    """
    import re
    t = (sku or "").lower().strip()
    for depan in _AWALAN_JENIS:
        if t.startswith(depan):
            t = t[len(depan):]
            break
    for dari, ke in _SAMA_SAJA:
        t = t.replace(dari, ke)
    t = re.sub(r"[^a-z0-9]+", "", t)
    # "Dahlia-Grey" dan "Dahlia-Grey-All Size" adalah produk yang sama:
    # satu kanal mencantumkan ukuran tunggalnya, satunya tidak.
    if t.endswith("allsize") and len(t) > len("allsize"):
        t = t[: -len("allsize")]
    return t


@router.get("/sku-alias")
async def list_sku_aliases(
    marketplace: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    q = select(SKUAlias).order_by(SKUAlias.created_at.desc())
    if marketplace:
        q = q.where(SKUAlias.marketplace == marketplace)
    rows = (await db.execute(q)).scalars().all()
    return [
        {
            "id":            r.id,
            "alias_sku":     r.alias_sku,
            "canonical_sku": r.canonical_sku,
            "marketplace":   r.marketplace,
            "source":        r.source,
            "confidence":    float(r.confidence) if r.confidence is not None else None,
            "created_at":    r.created_at.isoformat() if r.created_at else None,
            "created_by":    r.created_by,
        }
        for r in rows
    ]


@router.get("/sku-alias/suggestions")
async def get_sku_alias_suggestions(
    marketplace: str = Query("shopee", description="Marketplace yg SKU-nya belum match"),
    min_confidence: float = Query(20.0, ge=0, le=100),
    db: AsyncSession = Depends(get_db),
):
    sku_in_sales = (await db.execute(
        select(
            CleanSales.seller_sku,
            func.max(CleanSales.product_name).label("product_name"),
            func.sum(CleanSales.quantity).label("total_qty"),
            func.max(CleanSales.variation).label("variation"),
        )
        .where(
            CleanSales.marketplace == marketplace,
            CleanSales.seller_sku.isnot(None),
            CleanSales.is_fake_order == False,  # noqa: E712
            # Yang relevan sekarang: produk yang masih terjual setengah tahun terakhir.
            func.coalesce(CleanSales.paid_time, CleanSales.created_at)
            >= datetime.now(timezone.utc) - timedelta(days=180),
        )
        .group_by(CleanSales.seller_sku)
    )).all()

    sku_names = {r.seller_sku: (r.product_name or "", r.total_qty or 0, r.variation or "") for r in sku_in_sales}
    dari_penjualan = set(sku_names)

    # SKU LISTING ikut, bukan hanya yang pernah terjual. Alias dipakai untuk
    # menyamakan stok antar kanal, dan katalog yang baru dibuka belum punya
    # penjualan sama sekali — dari penjualan saja SKU-nya tidak pernah muncul
    # di sini, lalu stoknya terhitung sebagai produk lain di Stok Gudang.
    # Nyata: 64 SKU Lazada (935 unit) adalah produk yang sama dengan SKU
    # TikTok/Shopee, hanya beda ejaan akhiran ukuran ("edelweis-mocca-int:
    # standar" vs "edelweis-mocca-standar").
    model_snapshot = {"tiktok": TikTokStockSnapshot, "shopee": ShopeeStockSnapshot,
                      "lazada": LazadaStockSnapshot}.get(marketplace)
    status_aktif = {"tiktok": "ACTIVATE", "shopee": "NORMAL", "lazada": "active"}.get(marketplace)
    dari_listing: set[str] = set()
    if model_snapshot is not None:
        # Hanya listing AKTIF — listing nonaktif/lama tidak dijual, tidak perlu disamakan.
        baris_listing = (await db.execute(
            select(model_snapshot.seller_sku,
                   func.max(model_snapshot.product_name).label("product_name"))
            .where(model_snapshot.seller_sku.isnot(None), model_snapshot.status == status_aktif)
            .group_by(model_snapshot.seller_sku)
        )).all()
        for r in baris_listing:
            if not r.seller_sku:
                continue
            dari_listing.add(r.seller_sku)
            if r.seller_sku not in sku_names:
                sku_names[r.seller_sku] = (r.product_name or "", 0, "")

    existing_hpp = set(
        (await db.execute(
            select(MasterHPPHistory.seller_sku.distinct())
            .where(MasterHPPHistory.seller_sku.in_(list(sku_names.keys())))
        )).scalars().all()
    )

    existing_aliased = set(
        (await db.execute(
            select(SKUAlias.alias_sku)
            .where(
                SKUAlias.marketplace == marketplace,
                SKUAlias.alias_sku.in_(list(sku_names.keys())),
            )
        )).scalars().all()
    )

    unmatched = [
        sku for sku in sku_names.keys()
        if sku not in existing_hpp and sku not in existing_aliased
    ]

    if not unmatched:
        return {"unmatched_count": 0, "suggestions": []}

    candidates_rows = (await db.execute(
        select(MasterSKU.seller_sku, MasterSKU.nama_produk, MasterSKU.variasi)
    )).all()
    candidates = [(r.seller_sku, r.nama_produk or "", r.variasi or "") for r in candidates_rows]

    # Indeks pasangan PASTI ke seluruh master: ejaan identik (ketat), atau bagian SKU yang
    # sama tanpa memandang urutan & kata ukuran tunggal ("Verbena-One Size-Hitam" = "Verbena-Hitam").
    idx_ketat: dict[str, set[str]] = {}
    idx_bagian: dict[frozenset, set[str]] = {}
    for cs, _, _ in candidates:
        idx_ketat.setdefault(_sku_normal_ketat(cs), set()).add(cs)
        idx_bagian.setdefault(_bagian_sku(cs), set()).add(cs)
    awalan_master = {_bagian_pertama(cs) for cs, _, _ in candidates if "-" in cs}

    suggestions = []
    for alias_sku in unmatched:
        sama = {c for c in idx_ketat.get(_sku_normal_ketat(alias_sku), set())}
        if alias_sku in sama or any(c.lower() == alias_sku.lower() for c in sama):
            continue   # SKU yang sama persis ada di master — masalahnya HPP kosong, bukan alias
        if not sama:
            sama = idx_bagian.get(_bagian_sku(alias_sku), set())
        pasti = next(iter(sama)) if len(sama) == 1 else None
        nama_alias, qty, variasi_alias = sku_names[alias_sku]
        alias_combined = f"{nama_alias} {variasi_alias} {alias_sku}"

        # Ejaan SKU yang sama persis setelah dinormalkan = pasangan yang
        # nyaris pasti, dan harus menang telak atas kemiripan nama. Tanpa ini
        # "Edelweis-...-Int: Standar" -> "Edelweis-...-Standar" (benar) bernilai
        # sama rendahnya dengan "Gladiol-Salem-Peach" -> "Jasmin-Peach" (salah).
        normal_alias = _sku_normal(alias_sku)
        scored = []
        for cand_sku, cand_nama, cand_variasi in candidates:
            if normal_alias and _sku_normal(cand_sku) == normal_alias:
                scored.append((99.0, cand_sku, cand_nama, cand_variasi))
                continue
            cand_combined = f"{cand_nama} {cand_variasi} {cand_sku}"
            # Kemiripan NAMA tidak pernah pasti (satu listing bisa berisi atasan & kulot):
            # dibatasi di bawah 99 yang khusus untuk ejaan SKU identik.
            score = min(95.0, _similarity_score(alias_combined, cand_combined))
            if score >= min_confidence:
                scored.append((score, cand_sku, cand_nama, cand_variasi))

        scored.sort(key=lambda x: -x[0])
        top = scored[:3]

        if pasti:
            kelompok = "pasti"
        elif top and _bagian_pertama(alias_sku) in awalan_master:
            kelompok = "kandidat"
        else:
            # Varian produk ini belum ada di Master SKU (mis. master hanya "Zinnia" tanpa warna):
            # yang dibutuhkan mendaftarkannya + HPP, bukan alias.
            kelompok = "belum_terdaftar"
        suggestions.append({
            "alias_sku":     alias_sku,
            "marketplace":   marketplace,
            "pasti":         pasti,
            "kelompok":      kelompok,
            "product_name":  nama_alias,
            "variation":     variasi_alias,
            "qty_sold":      int(qty),
            "asal":          ("keduanya" if alias_sku in dari_penjualan and alias_sku in dari_listing
                              else "penjualan" if alias_sku in dari_penjualan else "listing"),
            "candidates": [
                {
                    "canonical_sku": cs,
                    "nama_produk":   cn,
                    "variasi":       cv,
                    "confidence":    sc,
                }
                for sc, cs, cn, cv in top
            ],
        })

    suggestions.sort(
        key=lambda s: -(s["candidates"][0]["confidence"] if s["candidates"] else 0)
    )

    return {
        "unmatched_count": len(suggestions),
        "dari_listing":    sum(1 for s in suggestions if s["asal"] == "listing"),
        "per_kelompok":    {k: sum(1 for s in suggestions if s["kelompok"] == k)
                            for k in ("pasti", "kandidat", "belum_terdaftar")},
        "suggestions":     suggestions,
    }


_KATA_UKURAN_TUNGGAL = {"onesize", "allsize", "standar", "intstandar", "freesize"}


def _bagian_pertama(sku: str) -> str:
    import re
    t = (sku or "").split("-")[0].lower().strip() + " "
    for depan in _AWALAN_JENIS:
        if t.startswith(depan):
            t = t[len(depan):]
            break
    return re.sub(r"[^a-z0-9]+", "", t)


def _bagian_sku(sku: str) -> frozenset:
    import re
    bagian = {re.sub(r"[^a-z0-9]+", "", b.lower()) for b in (sku or "").split("-")}
    return frozenset(b for b in bagian if b and b not in _KATA_UKURAN_TUNGGAL)


def _sku_normal_ketat(sku: str) -> str:
    """Seperti _sku_normal tapi TANPA membuang awalan jenis ("set ", "kemeja ", ...):
    "Set Edelweis-Grey" dan "Edelweis-Grey" bisa barang berbeda."""
    import re
    t = (sku or "").lower().strip()
    for dari, ke in _SAMA_SAJA:
        t = t.replace(dari, ke)
    t = re.sub(r"[^a-z0-9]+", "", t)
    if t.endswith("allsize") and len(t) > len("allsize"):
        t = t[: -len("allsize")]
    return t


@router.post("/sku-alias/terapkan-pasti")
async def terapkan_alias_pasti(
    body: dict,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "staff")),
):
    """Simpan alias HANYA untuk pasangan yang ejaan SKU-nya identik setelah dinormalkan
    (beda huruf besar/kecil, spasi/tanda hubung, "All Size") dan kandidatnya tunggal.
    Body: { marketplace, cek_saja?: bool } — cek_saja=true hanya mengembalikan daftarnya."""
    marketplace = (body.get("marketplace") or "").strip()
    if marketplace not in ("tiktok", "shopee", "lazada"):
        raise HTTPException(422, "marketplace wajib: tiktok|shopee|lazada")
    saran = await get_sku_alias_suggestions(marketplace=marketplace, min_confidence=20.0, db=db)
    pasti = [{"alias_sku": s["alias_sku"], "canonical_sku": s["pasti"]}
             for s in saran["suggestions"] if s.get("pasti")]
    if body.get("cek_saja") or not pasti:
        return {"status": "ok", "jumlah": len(pasti), "pasangan": pasti, "disimpan": 0}

    for p in pasti:
        stmt = pg_insert(SKUAlias).values(
            alias_sku=p["alias_sku"], canonical_sku=p["canonical_sku"], marketplace=marketplace,
            source="auto_ejaan", confidence=99, created_by=current_user.username,
        ).on_conflict_do_nothing(index_elements=["alias_sku", "marketplace"])
        await db.execute(stmt)
    await log_action(
        db, user=current_user, action="CREATE_SKU_ALIAS_MASSAL", resource_type="sku_alias",
        resource_id=marketplace, detail={"jumlah": len(pasti), "pasangan": pasti[:200]},
        ip_address=get_client_ip(request),
    )
    await db.commit()
    return {"status": "ok", "jumlah": len(pasti), "pasangan": pasti, "disimpan": len(pasti)}


@router.post("/sku-alias")
async def create_sku_alias(
    body: dict,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "staff")),
):
    alias_sku     = (body.get("alias_sku") or "").strip()
    canonical_sku = (body.get("canonical_sku") or "").strip()
    marketplace   = (body.get("marketplace") or "").strip()
    if not (alias_sku and canonical_sku and marketplace):
        raise HTTPException(422, "alias_sku, canonical_sku, marketplace wajib")

    exists = (await db.execute(
        select(MasterSKU.seller_sku).where(MasterSKU.seller_sku == canonical_sku)
    )).scalar_one_or_none()
    if not exists:
        raise HTTPException(404, f"canonical_sku '{canonical_sku}' tidak ada di master_sku")

    confidence = body.get("confidence")
    source = body.get("source", "manual")

    try:
        stmt = pg_insert(SKUAlias).values(
            alias_sku=alias_sku,
            canonical_sku=canonical_sku,
            marketplace=marketplace,
            source=source,
            confidence=confidence,
            created_by=current_user.username,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["alias_sku", "marketplace"],
            set_={
                "canonical_sku": stmt.excluded.canonical_sku,
                "source":        stmt.excluded.source,
                "confidence":    stmt.excluded.confidence,
            },
        )
        await db.execute(stmt)

        await log_action(
            db, user=current_user, action="CREATE_SKU_ALIAS",
            resource_type="sku_alias",
            resource_id=f"{alias_sku}@{marketplace}",
            detail={"canonical_sku": canonical_sku, "confidence": confidence},
            ip_address=get_client_ip(request),
        )
        await db.commit()
        return {"status": "ok"}
    except Exception as e:
        await db.rollback()
        import traceback
        traceback.print_exc()
        raise HTTPException(500, f"Create alias error: {type(e).__name__}: {str(e)[:300]}")


@router.delete("/sku-alias/{alias_id}")
async def delete_sku_alias(
    alias_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role("superadmin", "staff")),
):
    row = (await db.execute(
        select(SKUAlias).where(SKUAlias.id == alias_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "Alias tidak ditemukan")
    await db.execute(delete(SKUAlias).where(SKUAlias.id == alias_id))
    await log_action(
        db, user=current_user, action="DELETE_SKU_ALIAS",
        resource_type="sku_alias",
        resource_id=f"{row.alias_sku}@{row.marketplace}",
        detail={"canonical_sku": row.canonical_sku},
        ip_address=get_client_ip(request),
    )
    await db.commit()
    return {"status": "ok"}
