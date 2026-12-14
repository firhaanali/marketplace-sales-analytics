"""New products that show up in orders: register them in Master SKU, and tell the owner once when they sell
without an HPP.

13 Dec 2026: Azalea, a new TikTok listing, sold 22 orders in its first evening with no HPP. Order profit, the
break-even guard for prices and promos, and the loss alarm all skip a SKU without HPP, and the HPP form
refused the SKU because nobody had added it to Master SKU yet. The only sign was a dashboard card.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, bindparam, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import CleanSales, MasterSKU, SKUAlias
from services.teks_id import WIB, mp, tanggal
from services.merek import nama_model

logger = get_logger(__name__)

JENDELA_HARI = 7


def nama_produk(judul: str | None, sku: str | None) -> str:
    """"TOKO CONTOH Azalea | Setelan ..." -> "Azalea"; without a usable title, the SKU's first part."""
    nama = nama_model(judul)
    return (nama or (sku or "").split("-")[0].strip() or "Tanpa nama")[:100]


def pilih_baru(baris, dikenal: set[str]) -> list[dict]:
    """Rows (seller_sku, judul, variasi) whose SKU is neither registered nor an alias, in any letter case.
    A case variant of a known SKU needs an alias, not a second product."""
    baru, lihat = [], set(dikenal)
    for r in baris:
        sku = (r.seller_sku or "").strip()
        if not sku or sku.lower() in lihat:
            continue
        lihat.add(sku.lower())
        baru.append({"seller_sku": sku, "nama_produk": nama_produk(r.judul, sku), "variasi": r.variasi})
    return baru


async def daftarkan(db: AsyncSession, baris) -> list[str]:
    """Insert the new SKUs among `baris` into master_sku. Does not commit."""
    kecil = list({(r.seller_sku or "").strip().lower() for r in baris} - {""})
    if not kecil:
        return []
    dikenal = set((await db.execute(
        select(func.lower(MasterSKU.seller_sku)).where(func.lower(MasterSKU.seller_sku).in_(kecil)))).scalars())
    dikenal |= set((await db.execute(
        select(func.lower(SKUAlias.alias_sku)).where(func.lower(SKUAlias.alias_sku).in_(kecil)))).scalars())
    baru = pilih_baru(baris, dikenal)
    if baru:
        await db.execute(pg_insert(MasterSKU).values(baru).on_conflict_do_nothing(index_elements=["seller_sku"]))
        logger.info("SKU baru dari pesanan didaftarkan: %s", ", ".join(b["seller_sku"] for b in baru))
    return [b["seller_sku"] for b in baru]


async def daftarkan_dari_pesanan(db: AsyncSession, skus) -> list[str]:
    """Register the given SKUs if they appear in orders, so an HPP can be saved for them. Does not commit."""
    skus = list({str(s).strip() for s in skus} - {""})
    if not skus:
        return []
    baris = (await db.execute(
        select(CleanSales.seller_sku, func.max(CleanSales.product_name).label("judul"),
               func.max(CleanSales.variation).label("variasi"))
        .where(CleanSales.seller_sku.in_(skus)).group_by(CleanSales.seller_sku))).all()
    return await daftarkan(db, baris)


def kelompokkan(baris) -> list[dict]:
    """SKUs without HPP grouped per product, largest seller first."""
    per = {}
    for r in baris:
        nama = nama_produk(r.judul, r.seller_sku)
        p = per.setdefault(nama, {"nama": nama, "sku": set(), "mp": set(), "pcs": 0, "pertama": r.pertama})
        p["sku"].add(r.seller_sku.strip())
        p["mp"].add(r.marketplace)
        p["pcs"] += int(r.pcs or 0)
        if r.pertama and (not p["pertama"] or r.pertama < p["pertama"]):
            p["pertama"] = r.pertama
    return sorted(per.values(), key=lambda p: -p["pcs"])


def pesan(produk: list[dict]) -> str:
    baris = [f"• {p['nama']}: {p['pcs']} pcs sejak {tanggal(p['pertama'], jam=True)}, "
             f"{len(p['sku'])} SKU di {', '.join(mp(m) for m in sorted(p['mp']))}" for p in produk[:10]]
    lagi = f"\nDan {len(produk) - 10} produk lainnya." if len(produk) > 10 else ""
    return ("Ada produk baru yang sudah terjual tapi belum punya HPP:\n" + "\n".join(baris) + lagi
            + "\n\nSelama HPP kosong, laba pesanannya tidak dihitung, dan pengaman harga serta alarm rugi tidak bisa "
              "mengecek apakah produk ini dijual di bawah modal. Isi HPP-nya di Master Data, tab HPP.")


async def periksa(db: AsyncSession) -> dict:
    """After each order sync: register SKUs seen in the last JENDELA_HARI days, then alert once per product
    that sold (not fake, not cancelled) without an HPP. Commits."""
    from services.hpp_lookup import get_hpp_bulk
    from services.warta import peringatan

    nyata = and_(CleanSales.is_fake_order.is_not(True), CleanSales.settlement_status != "dibatalkan",
                 CleanSales.net_sales > 0)
    baris = (await db.execute(
        select(CleanSales.marketplace, CleanSales.seller_sku,
               func.max(CleanSales.product_name).label("judul"), func.max(CleanSales.variation).label("variasi"),
               func.coalesce(func.sum(CleanSales.quantity).filter(nyata), 0).label("pcs"),
               func.min(CleanSales.paid_time).filter(nyata).label("pertama"))
        .where(CleanSales.paid_time >= datetime.now(timezone.utc) - timedelta(days=JENDELA_HARI),
               CleanSales.seller_sku.is_not(None), CleanSales.seller_sku != "")
        .group_by(CleanSales.marketplace, CleanSales.seller_sku))).all()
    terdaftar = await daftarkan(db, baris)
    await db.commit()

    hari = datetime.now(WIB).date()
    tanpa = []
    for kanal in {r.marketplace for r in baris if r.pcs > 0}:
        dijual = [r for r in baris if r.marketplace == kanal and r.pcs > 0]
        hpp = await get_hpp_bulk(db, [(r.seller_sku.strip(), hari) for r in dijual], kanal)
        tanpa += [r for r in dijual if not hpp.get((r.seller_sku.strip(), hari))]
    produk = kelompokkan(tanpa)
    if not produk:
        return {"terdaftar": terdaftar, "dikabari": []}

    kunci = {p["nama"]: f"warta:tanpa_hpp:{p['nama'].lower()}" for p in produk}
    sudah = set((await db.execute(
        text("select kunci from push_state where kunci in :k").bindparams(bindparam("k", expanding=True)),
        {"k": list(kunci.values())})).scalars())
    baru = [p for p in produk if kunci[p["nama"]] not in sudah]
    if baru and await peringatan("Produk baru terjual tanpa HPP", pesan(baru), url="/master?tab=hpp"):
        for p in baru:
            await db.execute(text(
                "INSERT INTO push_state (kunci, nilai, diubah_at) VALUES (:k, :v, now()) ON CONFLICT (kunci) DO NOTHING"),
                {"k": kunci[p["nama"]], "v": hari.isoformat()})
        await db.commit()
    return {"terdaftar": terdaftar, "dikabari": [p["nama"] for p in baru]}
