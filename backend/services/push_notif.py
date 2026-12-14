"""Web Push — notifikasi ke perangkat yang berlangganan, juga saat aplikasi tertutup.

Aktif hanya bila VAPID_PUBLIC_KEY & VAPID_PRIVATE_KEY terisi. Langganan yang ditolak push
service (404/410) dihapus. Pesanan baru dideteksi dari `clean_sales.created_at`, dengan penanda
"sampai kapan sudah diberi tahu" di `push_state` supaya restart server tidak mengirim ulang.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from config.settings import settings
from models.models import CleanSales
from services.status_pesanan import STATUS_BUCKET
from services.merek import nama_model

logger = get_logger(__name__)

_WIB = timezone(timedelta(hours=7))
BATAS_MENDESAK_DETIK = 12 * 3600


def aktif() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _kirim_satu(sub: dict, payload: str) -> int:
    """Blokir (pywebpush memakai requests). Mengembalikan kode HTTP; 0 = galat jaringan."""
    from pywebpush import WebPushException, webpush
    try:
        webpush(
            subscription_info=sub, data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=3600,
        )
        return 201
    except WebPushException as e:
        return int(getattr(e.response, "status_code", 0) or 0)
    except Exception:  # noqa: BLE001
        return 0


async def kirim(db: AsyncSession, judul: str, isi: str, url: str = "/pesanan",
                tag: str = "pesanan-baru", user_id: int | None = None, peran: str | None = None) -> dict:
    if not aktif():
        return {"terkirim": 0, "dihapus": 0, "aktif": False}
    q = "SELECT pl.id, pl.endpoint, pl.p256dh, pl.auth FROM push_langganan pl"
    params: dict = {}
    if peran is not None:
        q += " JOIN users u ON u.id = pl.user_id AND u.role = :r AND u.is_active"
        params["r"] = peran
    if user_id is not None:
        q += " WHERE pl.user_id = :u"
        params["u"] = user_id
    subs = (await db.execute(text(q), params)).all()
    payload = json.dumps({"judul": judul, "isi": isi, "url": url, "tag": tag})
    terkirim, hapus = 0, []
    for s in subs:
        kode = await asyncio.to_thread(
            _kirim_satu, {"endpoint": s.endpoint, "keys": {"p256dh": s.p256dh, "auth": s.auth}}, payload)
        if kode in (404, 410):
            hapus.append(s.id)
        elif 200 <= kode < 300:
            terkirim += 1
            await db.execute(text("UPDATE push_langganan SET terakhir_ok = now() WHERE id = :i"), {"i": s.id})
    if hapus:
        await db.execute(text("DELETE FROM push_langganan WHERE id = ANY(:ids)"), {"ids": hapus})
    await db.commit()
    return {"terkirim": terkirim, "dihapus": len(hapus), "aktif": True}


async def _ambil_sejak(db: AsyncSession) -> datetime | None:
    r = (await db.execute(text("SELECT nilai FROM push_state WHERE kunci = 'pesanan_sejak'"))).scalar_one_or_none()
    return datetime.fromisoformat(r) if r else None


async def _simpan_sejak(db: AsyncSession, t: datetime) -> None:
    await db.execute(text(
        "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('pesanan_sejak', :v, now()) "
        "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"), {"v": t.isoformat()})
    await db.commit()


_MAKS_DIKABARI = 2000


# Salinan memori daftar di atas. Pemeriksa pesanan membacanya tiap menit; membacanya dari DB
# membuat Neon tidak pernah tidur dan menarik ±60 KB per menit (egress ±2,6 GB/bulan).
# Aman karena hanya proses ini yang menulisnya (Railway 1 replika).
_dikabari: dict = {"dimuat": False, "isi": None}


async def _daftar_dikabari(db: AsyncSession) -> list[str] | None:
    if not _dikabari["dimuat"]:
        r = (await db.execute(text("SELECT nilai FROM push_state WHERE kunci = 'pesanan_dikabari'"))).scalar_one_or_none()
        _dikabari.update(dimuat=True, isi=json.loads(r) if r else None)
    return _dikabari["isi"]


async def ambil_dikabari(db: AsyncSession) -> set[str] | None:
    """Kunci `marketplace:order_id` yang sudah dikabari; None = penanda belum pernah ditanam."""
    d = await _daftar_dikabari(db)
    return set(d) if d is not None else None


async def tandai_dikabari(db: AsyncSession, kunci: list[str]) -> None:
    lama = await _daftar_dikabari(db) or []
    ada = set(lama)
    semua = (lama + [k for k in dict.fromkeys(kunci) if k not in ada])[-_MAKS_DIKABARI:]
    await db.execute(text(
        "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES ('pesanan_dikabari', :v, now()) "
        "ON CONFLICT (kunci) DO UPDATE SET nilai = EXCLUDED.nilai, diubah_at = now()"), {"v": json.dumps(semua)})
    await db.commit()
    _dikabari.update(dimuat=True, isi=semua)


def _nama(p: str | None) -> str:
    return nama_model(p) or "Pesanan"


async def kabari(db: AsyncSession, pesanan: list[dict]) -> dict:
    """pesanan: {marketplace, order_id, produk, qty, nilai}. Ditandai dulu baru dikirim —
    lebih baik satu notifikasi terlewat daripada dikirim berulang."""
    await tandai_dikabari(db, [f"{p['marketplace']}:{p['order_id']}" for p in pesanan])
    nilai = sum(float(p.get("nilai") or 0) for p in pesanan)
    isi = ", ".join(f"{_nama(p.get('produk'))} ×{int(p.get('qty') or 0)}" for p in pesanan[:3])
    if len(pesanan) > 3:
        isi += f" +{len(pesanan) - 3} lagi"
    judul = "Pesanan baru" if len(pesanan) == 1 else f"{len(pesanan)} pesanan baru"
    # Kurir instan/sameday memberi tenggat beberapa jam saja; satu yang terlewat dibatalkan
    # otomatis dan menjebol metrik toko (Shopee Nov 2026: non-fulfillment & batal 25%).
    batas = [p["batas_kirim"] for p in pesanan if p.get("batas_kirim")]
    if batas and min(batas) - time.time() < BATAS_MENDESAK_DETIK:
        jam = datetime.fromtimestamp(min(batas), _WIB).strftime("%H:%M")
        judul += f" · kirim sebelum {jam}"
    return await kirim(db, judul, f"{isi} · Rp {nilai:,.0f}".replace(",", "."))


async def notifikasi_pesanan_baru(db: AsyncSession) -> dict:
    if not aktif():
        return {"aktif": False}
    mulai = datetime.now(timezone.utc)
    sejak = await _ambil_sejak(db)
    if sejak is None:
        await _simpan_sejak(db, mulai)
        return {"aktif": True, "pertama": True}
    rows = (await db.execute(
        select(CleanSales.marketplace, CleanSales.order_id,
               func.max(CleanSales.product_name).label("produk"),
               func.sum(CleanSales.quantity).label("qty"),
               func.sum(CleanSales.net_sales).label("nilai"))
        .where(CleanSales.created_at > sejak, CleanSales.is_fake_order.is_not(True),
               STATUS_BUCKET.in_(("diproses", "dikirim", "selesai")))
        .group_by(CleanSales.marketplace, CleanSales.order_id)
        .limit(50)
    )).all()
    # Penanda maju lebih dulu: kalau pengiriman gagal di tengah, lebih baik melewatkan satu
    # putaran daripada mengirim ulang pesanan yang sama berkali-kali.
    await _simpan_sejak(db, mulai)
    # Yang sudah dikabari pemeriksa tiap menit (services/pesanan_masuk) tidak dikirim lagi.
    dikabari = await ambil_dikabari(db) or set()
    pesanan = [{"marketplace": r.marketplace, "order_id": r.order_id, "produk": r.produk,
                "qty": r.qty, "nilai": r.nilai}
               for r in rows if f"{r.marketplace}:{r.order_id}" not in dikabari]
    if not pesanan:
        return {"aktif": True, "baru": 0}
    hasil = await kabari(db, pesanan)
    return {"aktif": True, "baru": len(pesanan), **hasil}
