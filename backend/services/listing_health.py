"""
Monitor kesehatan listing — deteksi produk yang dibekukan/ditolak marketplace.

Latar: Dahlia ditolak TikTok ("Inconsistent Brand Violation") dan produk
CAPE x JOOL kena "Re-listing of Poor Product Violation" tanpa seller tahu —
listing menggantung berbulan-bulan sementara stoknya tidak bisa terjual.
Pelanggaran berulang juga menekan jangkauan seluruh toko, bukan cuma produk
yang kena.

Tidak ada panggilan API di sini: alasan moderasi sudah ditangkap
`tiktok_inventory.sync_tiktok_inventory` (yang memang fetch detail tiap produk)
dan disimpan di kolom `audit_reasons`. Service ini hanya membaca snapshot.

Anti-dobel lewat `listing_issue_log` — satu notifikasi per (produk, status).
"""
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ListingIssueLog
from services.warta import peringatan

logger = get_logger(__name__)

# Status yang berarti listing TIDAK bisa terjual bukan karena kehendak seller.
# SELLER_DEACTIVATED & UNLIST sengaja TIDAK masuk — itu keputusan seller sendiri.
STATUS_BERMASALAH = {
    "tiktok": ("FAILED", "FREEZE", "PLATFORM_DEACTIVATED"),
    "shopee": ("BANNED", "REVIEWING"),
}

# Shopee tidak memberi alasan per-produk seperti audit_failed_reasons TikTok,
# jadi kolomnya kosong — status-nya sendiri sudah cukup sebagai peringatan.
TABEL = {
    "tiktok": ("tiktok_stock_snapshot", "tiktok_product_id", "audit_reasons"),
    "shopee": ("shopee_stock_snapshot", "shopee_item_id", "null"),
}


def _aman(teks: str | None) -> str:
    """Buang karakter yang merusak parsing Markdown Telegram.

    Nama produk seperti `LOLA x JOOL | Rok *Premium*` bikin Telegram menolak
    seluruh pesan — peringatannya hilang total, bukan cuma formatnya berantakan.
    """
    return (teks or "?").translate(str.maketrans("", "", "_*`[]"))


async def bermasalah(db: AsyncSession, mp: str) -> list[dict]:
    tabel, kolom_id, kolom_alasan = TABEL[mp]
    status = STATUS_BERMASALAH[mp]
    rows = (await db.execute(text(f"""
      select {kolom_id}::text as produk_id,
             max(product_name) as nama,
             status,
             max({kolom_alasan}) as alasan,
             sum(stock_qty) as unit
      from {tabel}
      where status = any(:status)
      group by {kolom_id}, status
    """), {"status": list(status)})).all()
    return [{"marketplace": mp, "produk_id": r.produk_id, "nama": r.nama,
             "status": r.status, "alasan": r.alasan, "unit": int(r.unit or 0)}
            for r in rows]


async def scan_listing_health(db: AsyncSession) -> dict:
    rows: list[dict] = []
    for mp in STATUS_BERMASALAH:
        try:
            rows += await bermasalah(db, mp)
        except Exception as e:
            logger.warning("Scan listing %s gagal: %s", mp, e)

    if not rows:
        return {"bermasalah": 0, "baru": 0, "notified": False}

    sudah = {
        (r.marketplace, r.product_id, r.status)
        for r in (await db.execute(
            select(ListingIssueLog.marketplace, ListingIssueLog.product_id,
                   ListingIssueLog.status)
        )).all()
    }
    baru = [r for r in rows
            if (r["marketplace"], r["produk_id"], r["status"]) not in sudah]

    if not baru:
        return {"bermasalah": len(rows), "baru": 0, "notified": False}

    from services.teks_id import mp
    baris = "\n".join(
        f"• {(r['nama'] or '?')[:40]} ({mp(r['marketplace'])}): {r['status']}, stok {r['unit']}. "
        f"Alasan: {(r['alasan'] or 'tidak disebutkan')[:90]}"
        for r in baru[:10]
    )
    sisa = f"\nDan {len(baru) - 10} produk lainnya." if len(baru) > 10 else ""
    teks = (
        f"{len(baru)} produk bermasalah di marketplace:\n{baris}{sisa}\n\n"
        "Perbaiki atau ajukan banding lewat Seller Center, menu Produk. "
        "Pelanggaran yang berulang menurunkan jangkauan seluruh toko."
    )
    ok = await peringatan(f"{len(baru)} listing bermasalah", teks, url="/insight?tab=optimasi")

    # Catat HANYA kalau terkirim. Kalau Telegram mati/belum dikonfigurasi,
    # biarkan tidak tercatat supaya dicoba lagi siklus berikutnya — peringatan
    # yang hilang diam-diam jauh lebih berbahaya daripada satu notifikasi ulang.
    if ok:
        await db.execute(
            pg_insert(ListingIssueLog)
            .values([{
                "marketplace": r["marketplace"],
                "product_id": r["produk_id"],
                "status": r["status"],
                "reasons": r["alasan"],
            } for r in baru])
            .on_conflict_do_nothing(index_elements=["marketplace", "product_id", "status"])
        )
        await db.commit()

    logger.info("Listing health: %d bermasalah, %d baru, telegram=%s",
                len(rows), len(baru), ok)
    return {"bermasalah": len(rows), "baru": len(baru), "notified": ok}
