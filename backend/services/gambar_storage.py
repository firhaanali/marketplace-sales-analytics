"""Catalog images in a public Supabase Storage bucket instead of bytea in Postgres.

The images were ~86 MB of the 500 MB Free database quota, and each image request read its bytes out of the
database (egress). Objects are content-addressed (slug/sha.ext), so they never change and cache forever;
/catalog/image/{id} redirects to the public URL, which needs no key. Uploading needs SUPABASE_SECRET_KEY
(Project Settings > API Keys > Secret keys); the new keys go on the `apikey` header only, they are not JWTs.
"""
from __future__ import annotations

from urllib.parse import quote

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from services.supabase_usage import ref_proyek

logger = get_logger(__name__)

BUCKET = "katalog"
_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
_bucket_siap = False


class GagalStorage(Exception):
    pass


def aktif() -> bool:
    return bool(settings.SUPABASE_SECRET_KEY and ref_proyek())


def jalur(slug: str, sha: str, content_type: str) -> str:
    return f"{slug}/{sha}.{_EXT.get(content_type, 'img')}"


def _dasar() -> str:
    return f"https://{ref_proyek()}.supabase.co/storage/v1"


def url_publik(path: str) -> str:
    return f"{_dasar()}/object/public/{BUCKET}/{quote(path, safe='/')}"


def _kepala() -> dict:
    return {"apikey": settings.SUPABASE_SECRET_KEY}


async def _pastikan_bucket(http: httpx.AsyncClient) -> None:
    global _bucket_siap
    if _bucket_siap:
        return
    if (await http.get(f"{_dasar()}/bucket/{BUCKET}", headers=_kepala())).status_code != 200:
        await http.post(f"{_dasar()}/bucket", headers=_kepala(), json={
            "id": BUCKET, "name": BUCKET, "public": True,
            "allowed_mime_types": ["image/*"], "file_size_limit": 3 * 1024 * 1024})
        r = await http.get(f"{_dasar()}/bucket/{BUCKET}", headers=_kepala())
        if r.status_code != 200:
            raise GagalStorage(f"bucket {BUCKET} tidak bisa dibuat (HTTP {r.status_code})")
    _bucket_siap = True


async def unggah(http: httpx.AsyncClient, path: str, data: bytes, content_type: str) -> None:
    """Upload, then read the size back from the public URL: bytes are dropped from the DB only after this."""
    await _pastikan_bucket(http)
    r = await http.post(f"{_dasar()}/object/{BUCKET}/{quote(path, safe='/')}", content=data, headers={
        **_kepala(), "content-type": content_type, "x-upsert": "true", "cache-control": "max-age=31536000"})
    if r.status_code >= 300:
        raise GagalStorage(f"unggah HTTP {r.status_code}")
    cek = await http.head(url_publik(path))
    if cek.status_code != 200 or cek.headers.get("content-length") != str(len(data)):
        raise GagalStorage(f"baca ulang tidak cocok (HTTP {cek.status_code})")


async def ringkasan(db: AsyncSession) -> dict:
    r = (await db.execute(text("""
        select count(*) total,
               count(*) filter (where storage_path is not null) di_storage,
               count(*) filter (where bytes is not null) di_database,
               coalesce(sum(octet_length(bytes)), 0) byte_database
        from catalog_images
    """))).one()
    return {"aktif": aktif(), "total": r.total, "di_storage": r.di_storage, "di_database": r.di_database,
            "mb_di_database": round(r.byte_database / 1e6, 1)}


async def pindahkan(db: AsyncSession, batas: int) -> dict:
    """Moves up to `batas` images still held as bytea; a failed upload keeps its bytes."""
    if not aktif():
        return {"dipindah": 0, "gagal": [], "galat": "SUPABASE_SECRET_KEY belum diisi"}
    rows = (await db.execute(text(
        "select id, slug, sha, content_type, bytes from catalog_images "
        "where storage_path is null and bytes is not null order by id limit :n"), {"n": batas})).all()
    dipindah, gagal, contoh = 0, [], None
    async with httpx.AsyncClient(timeout=30) as http:
        for r in rows:
            path = jalur(r.slug, r.sha, r.content_type)
            try:
                await unggah(http, path, bytes(r.bytes), r.content_type)
            except (GagalStorage, httpx.HTTPError) as e:
                logger.warning("Pindah gambar %s gagal: %s", r.id, e if isinstance(e, GagalStorage) else type(e).__name__)
                gagal.append(r.id)
                continue
            await db.execute(text("update catalog_images set storage_path = :p, bytes = null where id = :id"),
                             {"p": path, "id": r.id})
            await db.commit()
            dipindah += 1
            contoh = contoh or {"id": r.id, "url": url_publik(path)}
    return {"dipindah": dipindah, "gagal": gagal, "contoh": contoh, **await ringkasan(db)}
