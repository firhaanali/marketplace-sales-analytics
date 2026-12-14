"""Stok gudang (stok induk) — hitung fisik, barang masuk/keluar, retur masuk,
dan pengiriman stok ke marketplace.

Mutasi, stok awal, dan retur hanya menulis buku mutasi gudang
(`stok_gudang_mutasi`). SATU-SATUNYA endpoint yang menulis ke marketplace
adalah POST /kirim: superadmin, ditolak di staging, mati selama
STOK_KIRIM_AKTIF=false, dan hanya mengirim persis angka yang dipratinjau
(token konfirmasi membawa sidiknya). Lihat services/stok_kirim.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from deps.auth import get_client_ip, get_current_user, require_role
from deps.staging import tolak_tulis_marketplace_di_staging
from models.models import User
from services.audit_service import log_action
from services.stok_kirim import (
    jadwalkan_kirim_setelah_mutasi,
    KirimDitolak, kesiapan, kirim_dari_pratinjau, log_terakhir, pratinjau as pratinjau_kirim,
)
from services.telegram_notify import notify_write_execute
from services.write_token import sign_action_token, verify_action_token
from services.stok_gudang import (
    JENIS_MANUAL, SARINGAN, MutasiTidakValid, ReturSudahDiterima, catat_mutasi,
    daftar_retur, muat_produk, pratinjau_stok_awal, rincian_sku, terapkan_stok_awal,
    terima_retur,
)
from services.galat import pesan_galat

router = APIRouter(prefix="/report/stok-gudang", tags=["stok-gudang"])

_staff = Depends(require_role("superadmin", "staff"))

_BELUM_MIGRASI = HTTPException(
    503, "Tabel stok gudang belum ada, migrasi 049 belum diterapkan "
         "(python -m db.migrate --terapkan, atau MIGRASI_OTOMATIS=true).")


class ItemMutasi(BaseModel):
    seller_sku: str = Field(..., min_length=1, max_length=200)
    qty: int = Field(..., ge=0, le=1_000_000)


class BodyMutasi(BaseModel):
    jenis: str = Field(..., description="|".join(JENIS_MANUAL))
    items: list[ItemMutasi] = Field(..., min_length=1, max_length=2000)
    catatan: str | None = Field(None, max_length=500)


def _pilih_kanal(kanal: str | None) -> set[str] | None:
    if not kanal:
        return None
    pilih = {k.strip().lower() for k in kanal.split(",") if k.strip()}
    return pilih or None


class BodyStokAwal(BaseModel):
    # None = semua SKU yang diusulkan pratinjau
    seller_skus: list[str] | None = Field(None, max_length=5000)
    # None = semua marketplace jadi patokan. Harus SAMA dengan yang dipakai
    # saat pratinjau — angkanya dihitung ulang di server.
    kanal: str | None = Field(None, max_length=200)


class BodyKirim(BaseModel):
    # Token dari GET /kirim/pratinjau — bukan `token` (nama itu dipakai
    # get_current_user sebagai cadangan JWT di query string).
    konfirmasi: str = Field(..., min_length=10, max_length=4000)


class BodyTerimaRetur(BaseModel):
    marketplace: str = Field(..., min_length=1, max_length=20)
    order_id: str = Field(..., min_length=1, max_length=64)
    items: list[ItemMutasi] = Field(..., min_length=1, max_length=50)
    catatan: str | None = Field(None, max_length=500)


@router.get("/produk")
async def get_produk(
    q: str | None = Query(None, description="nama produk / SKU"),
    saring: str = Query("semua", description="|".join(SARINGAN)),
    page: int = Query(1, ge=1),
    db: AsyncSession = Depends(get_db),
):
    if saring not in SARINGAN:
        raise HTTPException(422, f"saring harus salah satu: {', '.join(SARINGAN)}")
    try:
        return await muat_produk(db, q=q, saring=saring, page=page)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI


@router.get("/rincian")
async def get_rincian(sku: str = Query(..., min_length=1, max_length=200),
                      db: AsyncSession = Depends(get_db)):
    try:
        return await rincian_sku(db, sku)
    except MutasiTidakValid as e:
        raise HTTPException(422, pesan_galat(e))
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI


@router.post("/mutasi")
async def post_mutasi(
    body: BodyMutasi,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = _staff,
):
    try:
        hasil = await catat_mutasi(db, body.jenis, [i.model_dump() for i in body.items],
                                   body.catatan, oleh=user.username)
    except MutasiTidakValid as e:
        await db.rollback()
        raise HTTPException(422, pesan_galat(e))
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI
    await log_action(db, user=user, action=f"STOK_GUDANG_{body.jenis.upper()}",
                     resource_type="stok_gudang_mutasi",
                     resource_id=",".join(h["seller_sku"] for h in hasil)[:200],
                     detail={"items": hasil[:200], "jumlah": len(hasil), "catatan": body.catatan},
                     ip_address=get_client_ip(request))
    await db.commit()
    dikirim = jadwalkan_kirim_setelah_mutasi([h["seller_sku"] for h in hasil], user_id=user.id, username=user.username, peran=user.role)
    return {"status": "ok", "dicatat": len(hasil), "kirim_dijadwalkan": dikirim}


@router.get("/stok-awal/pratinjau")
async def get_stok_awal(
    kanal: str | None = Query(None, description="marketplace patokan, mis. tiktok,shopee"),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await pratinjau_stok_awal(db, _pilih_kanal(kanal))
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI


@router.post("/stok-awal")
async def post_stok_awal(
    body: BodyStokAwal,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = _staff,
):
    try:
        hasil = await terapkan_stok_awal(db, body.seller_skus, oleh=user.username,
                                         kanal_pilih=_pilih_kanal(body.kanal))
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI
    if hasil:
        await log_action(db, user=user, action="STOK_GUDANG_STOK_AWAL",
                         resource_type="stok_gudang_mutasi",
                         resource_id="SEMUA" if body.seller_skus is None
                         else ",".join(h["seller_sku"] for h in hasil)[:200],
                         detail={"items": hasil[:200], "jumlah": len(hasil),
                                 "kanal": body.kanal},
                         ip_address=get_client_ip(request))
        await db.commit()
    return {"status": "ok", "dicatat": len(hasil)}


@router.get("/retur")
async def get_retur(db: AsyncSession = Depends(get_db)):
    try:
        return {"retur": await daftar_retur(db)}
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI


@router.post("/retur/terima")
async def post_terima_retur(
    body: BodyTerimaRetur,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = _staff,
):
    try:
        hasil = await terima_retur(db, body.marketplace, body.order_id,
                                   [i.model_dump() for i in body.items],
                                   body.catatan, oleh=user.username)
    except MutasiTidakValid as e:
        await db.rollback()
        raise HTTPException(422, pesan_galat(e))
    except ReturSudahDiterima as e:
        await db.rollback()
        raise HTTPException(409, pesan_galat(e))
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI
    await log_action(db, user=user, action="STOK_GUDANG_RETUR_MASUK",
                     resource_type="stok_gudang_mutasi",
                     resource_id=f"{body.marketplace}:{body.order_id}",
                     detail={"items": hasil, "catatan": body.catatan},
                     ip_address=get_client_ip(request))
    await db.commit()
    dikirim = jadwalkan_kirim_setelah_mutasi([h["seller_sku"] for h in hasil if h.get("seller_sku")], user_id=user.id, username=user.username, peran=user.role)
    return {"status": "ok", "dicatat": len(hasil), "kirim_dijadwalkan": dikirim}


_AKSI_KIRIM = "kirim_stok"


@router.get("/kirim/pratinjau")
async def get_kirim_pratinjau(
    sku: list[str] | None = Query(None, description="batasi ke SKU ini (mis. uji 1 SKU)"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Apa yang AKAN dikirim. Superadmin juga menerima token konfirmasi bila
    pengiriman aktif — token membawa sidik persis angka ini + pilihan SKU."""
    pilih = {x.strip().lower() for x in sku if x.strip()} if sku else None
    try:
        data = await pratinjau_kirim(db, pilih)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI
    data["konfirmasi"] = None
    if data["aktif"] and user.role == "superadmin" and data["perubahan"]:
        data["konfirmasi"] = sign_action_token(
            action=_AKSI_KIRIM,
            params={"sidik": data["sidik"], "pilih": sorted(pilih) if pilih else None},
            user_id=user.id, shop_id="semua")
    return data


@router.get("/kirim/kesiapan")
async def get_kirim_kesiapan(db: AsyncSession = Depends(get_db),
                             user: User = Depends(get_current_user)):
    try:
        return await kesiapan(db)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise _BELUM_MIGRASI


@router.post("/kirim", dependencies=[Depends(tolak_tulis_marketplace_di_staging)])
async def post_kirim(
    body: BodyKirim,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_role("superadmin")),
):
    """MENULIS KE MARKETPLACE: kirim tersedia gudang ke listing yang berbeda."""
    tanda = verify_action_token(body.konfirmasi, expected_action=_AKSI_KIRIM,
                                user_id=user.id, shop_id="semua")
    params = tanda.get("params") or {}
    pilih = set(params["pilih"]) if params.get("pilih") else None
    try:
        hasil = await kirim_dari_pratinjau(db, pilih, params.get("sidik") or "",
                                           oleh=user.username)
    except KirimDitolak as e:
        await db.rollback()
        raise HTTPException(409, pesan_galat(e))
    await log_action(db, user=user, action="KIRIM_STOK", resource_type="stok_kirim_log",
                     resource_id=",".join(sorted(pilih))[:200] if pilih else "SEMUA",
                     detail={"ok": hasil["ok"], "gagal": hasil["gagal"],
                             "hasil": hasil["hasil"][:100]},
                     ip_address=get_client_ip(request))
    await db.commit()
    if hasil["ok"] or hasil["gagal"]:
        await notify_write_execute(
            action="KIRIM_STOK", user=user.username,
            summary=f"{hasil['ok']} listing berhasil, {hasil['gagal']} gagal",
            status="ok" if not hasil["gagal"] else "gagal")
    return hasil


@router.get("/bayangan")
async def get_bayangan(hari: int = Query(14, ge=1, le=30), db: AsyncSession = Depends(get_db)):
    from services.stok_bayangan import ringkasan
    try:
        return await ringkasan(db, hari)
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise HTTPException(503, "Tabel mode bayangan belum ada: migrasi 064 belum diterapkan.")


@router.get("/kirim/log")
async def get_kirim_log(
    limit: int = Query(100, ge=1, le=500),
    sku: str | None = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
):
    try:
        return {"log": await log_terakhir(db, limit, sku)}
    except (ProgrammingError, OperationalError):
        await db.rollback()
        raise HTTPException(503, "Tabel log kirim belum ada: migrasi 050 belum diterapkan.")
