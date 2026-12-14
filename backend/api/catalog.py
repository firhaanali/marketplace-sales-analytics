"""
Katalog produk publik — dikonsumsi website Toko Contoh.

Router ini SENGAJA tanpa autentikasi: website etalase dipanggil pengunjung
anonim. Karena itu isinya dijaga ketat hanya data yang memang untuk dipajang —
tidak ada HPP, laba, settlement, atau apa pun dari sisi internal.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import get_db
from services import gambar_storage

router = APIRouter(prefix="/catalog", tags=["catalog"])

# Gambar tidak pernah berubah isinya untuk id yang sama — kalau fotonya diganti
# di marketplace, URL sumbernya berbeda sehingga menghasilkan baris (dan id)
# baru. Jadi aman di-cache selamanya, dan CDN di depan website menanggung
# bebannya alih-alih backend ini.
CACHE_GAMBAR = "public, max-age=31536000, immutable"


def _bentuk(r) -> dict:
    return {
        "slug": r.slug,
        "nama": r.nama,
        "brand": r.brand,
        "kategori": r.kategori,
        "harga_min": float(r.harga_min) if r.harga_min is not None else None,
        "harga_max": float(r.harga_max) if r.harga_max is not None else None,
        "stok_total": r.stok_total,
        "tersedia": (r.stok_total or 0) > 0,
        "varian": r.varian or [],
        "dibuat_at": r.dibuat_at.isoformat() if r.dibuat_at else None,
        "terjual": r.terjual or 0,
        "harga_pasar": r.harga_pasar or {},
        "tautan": r.tautan or {},
        "gambar": [f"/catalog/image/{i}" for i in (r.gambar or []) if i],
    }


@router.get("/products")
async def daftar_produk(
    q: str | None = Query(None, description="Cari pada nama produk"),
    tersedia_saja: bool = Query(False),
    limit: int = Query(100, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
):
    """Daftar produk aktif. Deskripsi sengaja TIDAK disertakan — berat dan hanya
    dipakai di halaman detail."""
    rows = (await db.execute(text("""
        select p.slug, p.nama, p.brand, p.kategori, p.harga_min, p.harga_max,
               p.stok_total, p.varian, p.harga_pasar, p.tautan, p.dibuat_at, p.terjual,
               (select array_agg(i.id order by i.varian nulls first, i.urutan)
                  from catalog_images i where i.slug = p.slug and i.varian is null) gambar
        from catalog_products p
        where p.aktif
          and (cast(:q as text) is null or p.nama ilike '%' || cast(:q as text) || '%')
          and (not cast(:tersedia as boolean) or p.stok_total > 0)
        order by p.stok_total > 0 desc, p.nama
        limit :limit offset :offset
    """), {"q": q, "tersedia": tersedia_saja, "limit": limit, "offset": offset})).all()

    total = (await db.execute(text("""
        select count(*) from catalog_products
        where aktif and (cast(:q as text) is null or nama ilike '%' || cast(:q as text) || '%')
          and (not cast(:tersedia as boolean) or stok_total > 0)
    """), {"q": q, "tersedia": tersedia_saja})).scalar_one()

    return {"total": total, "items": [_bentuk(r) for r in rows]}


@router.get("/products/{slug}")
async def detail_produk(slug: str, db: AsyncSession = Depends(get_db)):
    r = (await db.execute(text("""
        select p.slug, p.nama, p.brand, p.kategori, p.harga_min, p.harga_max,
               p.stok_total, p.varian, p.kombinasi, p.harga_pasar, p.tautan,
               p.dibuat_at, p.terjual, p.deskripsi_html, p.berat_gram,
               (select array_agg(i.id order by i.varian nulls first, i.urutan)
                  from catalog_images i where i.slug = p.slug) gambar
        from catalog_products p
        where p.slug = :slug and p.aktif
    """), {"slug": slug})).first()
    if not r:
        raise HTTPException(status_code=404, detail="Produk tidak ditemukan")

    d = _bentuk(r)
    # Hanya di detail: daftar kombinasi bisa panjang (satu baris per
    # warna x ukuran) dan tidak ada gunanya di halaman daftar. Dulu ikut
    # diiklankan di daftar padahal query-nya tidak mengambil kolomnya, jadi
    # pemakai feed selalu menerima array kosong dan mengira produknya tak
    # bervarian.
    d["kombinasi"] = r.kombinasi or []
    d["deskripsi_html"] = r.deskripsi_html
    d["berat_gram"] = r.berat_gram
    return d


@router.get("/image/{image_id}")
async def gambar(image_id: int, db: AsyncSession = Depends(get_db)):
    r = (await db.execute(text(
        "select bytes, content_type, storage_path from catalog_images where id = :id"
    ), {"id": image_id})).first()
    if not r:
        raise HTTPException(status_code=404, detail="Gambar tidak ditemukan")
    if r.storage_path:
        # Moved to Supabase Storage: the object path is content-addressed, so the redirect is permanent too.
        return RedirectResponse(gambar_storage.url_publik(r.storage_path), status_code=301,
                                headers={"Cache-Control": CACHE_GAMBAR})
    return Response(content=bytes(r.bytes), media_type=r.content_type,
                    headers={"Cache-Control": CACHE_GAMBAR})
