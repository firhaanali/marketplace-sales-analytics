from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import TikTokStockSnapshot, CleanSales
from services.tiktok_client import TikTokClient
from services.snapshot_prune import tandai_listing_hilang

logger = get_logger(__name__)


PRODUCT_SEARCH_PATH = "/product/202309/products/search"
PRODUCT_DETAIL_PATH = "/product/202309/products"
PAGE_SIZE = 100


def _to_float(v) -> float | None:
    if v in (None, "", "0", 0):
        return None
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _parse_tiktok_price(s: dict) -> tuple[float | None, float | None]:
    """Ekstrak harga jual aktif + harga coret dari sku detail TikTok.

    Bentuk `price` bisa dict (v202309: sale_price/tax_exclusive_price/
    original_price) atau angka/string langsung. Robust ke beberapa shape
    karena field bisa beda antar versi API.
    """
    p = s.get("price")
    if isinstance(p, dict):
        sale = (_to_float(p.get("sale_price"))
                or _to_float(p.get("tax_exclusive_price"))
                or _to_float(p.get("tax_inclusive_price")))
        original = _to_float(p.get("original_price")) or _to_float(p.get("list_price"))
        return sale, original
    direct = _to_float(p)
    return direct, _to_float(s.get("original_price"))


async def _fetch_all_products(client: TikTokClient) -> list[dict]:
    return (await _fetch_all_products_lengkap(client))[0]


async def _fetch_all_products_lengkap(client: TikTokClient) -> tuple[list[dict], bool]:
    """Seperti _fetch_all_products, plus apakah daftarnya LENGKAP.

    Halaman yang gagal di tengah jalan menghentikan pengambilan dengan daftar
    terpotong; tanpa tanda ini, produk di halaman berikutnya akan dikira sudah
    dihapus dan ditandai TIDAK_ADA.
    """
    lengkap = False
    page_token = ""
    all_products: list[dict] = []
    safety_loop = 200
    while safety_loop > 0:
        safety_loop -= 1
        payload: dict[str, Any] = {
            "status": "ALL",
        }
        params = {"page_size": PAGE_SIZE}
        if page_token:
            params["page_token"] = page_token

        try:
            data = await client._post(PRODUCT_SEARCH_PATH, payload=payload, extra_params=params)
        except Exception as e:
            logger.warning("Product search gagal: %s", e)
            break

        products = data.get("products") or []
        all_products.extend(products)

        next_token = data.get("next_page_token") or ""
        if not next_token or not products:
            lengkap = True
            break
        page_token = next_token
        await asyncio.sleep(0.5)

    return all_products, lengkap


def _parse_audit_reasons(detail: dict) -> str | None:
    """Gabungkan alasan moderasi jadi satu baris.

    TikTok menaruh alasan penolakan di audit_failed_reasons[].reasons[] —
    mis. "Inconsistent Brand Violation", "Re-listing of Poor Product Violation".
    Kosong untuk listing sehat.
    """
    reasons: list[str] = []
    for blok in detail.get("audit_failed_reasons") or []:
        reasons.extend(blok.get("reasons") or [])
    return "; ".join(dict.fromkeys(reasons))[:500] or None


async def _fetch_product_detail(client: TikTokClient, product_id: str) -> dict:
    path = f"{PRODUCT_DETAIL_PATH}/{product_id}"
    try:
        return await client._get(path)
    except Exception as e:
        logger.warning("Product detail %s gagal: %s", product_id, e)
        return {}


async def _kumpulkan_baris(
    client: TikTokClient, produk: list[dict],
) -> tuple[list[dict], set[str], dict[str, set[str]], int]:
    snapshots: list[dict] = []
    produk_terlihat: set[str] = set()
    varian_terlihat: dict[str, set[str]] = {}
    detail_gagal = 0

    for prod in produk:
        product_id = str(prod.get("id") or prod.get("product_id") or "")
        if not product_id:
            continue
        produk_terlihat.add(product_id)

        detail = await _fetch_product_detail(client, product_id)
        await asyncio.sleep(0.3)
        if not detail:
            # Stok hanya ada di detail. Menulis dari hasil search berarti
            # menulis 0 — produk tampil "habis" padahal hanya gagal dibaca.
            # Angka terakhir dibiarkan sampai pengambilan berikutnya.
            detail_gagal += 1
            continue

        product_name = (
            detail.get("title")
            or detail.get("product_name")
            or prod.get("title")
            or ""
        )
        status = prod.get("status") or detail.get("status") or None
        audit_reasons = _parse_audit_reasons(detail)
        skus = detail.get("skus") or prod.get("skus") or []

        for s in skus:
            sku_id = str(s.get("id") or s.get("sku_id") or "")
            if not sku_id:
                continue
            varian_terlihat.setdefault(product_id, set()).add(sku_id)

            # Inventory field: TikTok V2 (202309) standard adalah inventory[]
            # dgn {quantity, warehouse_id}. Sum across warehouses utk total.
            stock_qty = 0
            stock_committed = 0
            gudang: list[dict] = []
            if isinstance(s.get("inventory"), list) and s["inventory"]:
                for inv in s["inventory"]:
                    qty = int(inv.get("quantity") or inv.get("available_quantity") or 0)
                    stock_qty += qty
                    stock_committed += int(inv.get("reserved_quantity") or 0)
                    # update_inventory menulis PER GUDANG — ID-nya wajib disimpan.
                    if inv.get("warehouse_id"):
                        gudang.append({"warehouse_id": str(inv["warehouse_id"]),
                                       "quantity": qty})

            seller_sku_from_api = s.get("seller_sku") or None

            price, original_price = _parse_tiktok_price(s)

            snapshots.append({
                "tiktok_sku_id":     sku_id,
                "tiktok_product_id": product_id,
                "seller_sku":        seller_sku_from_api,
                "product_name":      product_name[:200],
                "stock_qty":         stock_qty,
                "stock_committed":   stock_committed,
                "stock_available":   max(0, stock_qty - stock_committed),
                "price":             price,
                "original_price":    original_price,
                "status":            status,
                "audit_reasons":     audit_reasons,
                "gudang":            gudang or None,
            })

    return snapshots, produk_terlihat, varian_terlihat, detail_gagal


def judul_berubah(lama: dict[str, str], baru: list[dict]) -> list[tuple[str, str, str]]:
    """(product_id, old, new) for products whose title changed. A product seen for the first time is not
    a change; an empty new title (partial refresh) is never recorded."""
    hasil, dilihat = [], set()
    for s in baru:
        pid, judul = s.get("tiktok_product_id"), (s.get("product_name") or "").strip()
        if not pid or pid in dilihat or not judul:
            continue
        dilihat.add(pid)
        sebelum = (lama.get(pid) or "").strip()
        if sebelum and sebelum != judul:
            hasil.append((pid, sebelum, judul))
    return hasil


async def catat_judul_berubah(db: AsyncSession, snapshots: list[dict]) -> int:
    from sqlalchemy import text
    pids = list({s["tiktok_product_id"] for s in snapshots if s.get("tiktok_product_id")})
    if not pids:
        return 0
    try:
        async with db.begin_nested():
            lama = {r.pid: r.nama for r in (await db.execute(text(
                "select tiktok_product_id pid, max(product_name) nama from tiktok_stock_snapshot "
                "where tiktok_product_id = any(:p) group by 1"), {"p": pids})).all()}
            ubah = judul_berubah(lama, snapshots)
            for pid, sebelum, sesudah in ubah:
                await db.execute(text(
                    "insert into judul_produk_riwayat (marketplace, product_id, judul_lama, judul_baru) "
                    "values ('tiktok', :p, :a, :b)"), {"p": pid, "a": sebelum, "b": sesudah})
        if ubah:
            logger.info("Judul TikTok berubah: %d produk", len(ubah))
        return len(ubah)
    except Exception as e:  # noqa: BLE001 — never block the stock sync (e.g. migration 066 missing)
        logger.warning("Riwayat judul gagal dicatat: %s", str(e)[:200])
        return 0


async def _simpan_baris(db: AsyncSession, shop_id: str, snapshots: list[dict]) -> None:
    # Fallback resolve seller_sku dari clean_sales untuk SKU yg API tidak return
    # (rare case — SKU lama yg seller_sku field-nya kosong di TikTok)
    missing_seller_sku = [s["tiktok_sku_id"] for s in snapshots if not s.get("seller_sku")]
    if missing_seller_sku:
        sku_map_rows = (await db.execute(
            select(CleanSales.tiktok_sku_id, CleanSales.seller_sku)
            .where(
                CleanSales.tiktok_sku_id.in_(missing_seller_sku),
                CleanSales.seller_sku.isnot(None),
            )
            .order_by(CleanSales.paid_time.desc().nullslast())
        )).all()

        seller_by_tt: dict[str, str] = {}
        for r in sku_map_rows:
            if r.tiktok_sku_id and r.tiktok_sku_id not in seller_by_tt:
                seller_by_tt[r.tiktok_sku_id] = r.seller_sku

        for snap in snapshots:
            if not snap.get("seller_sku"):
                snap["seller_sku"] = seller_by_tt.get(snap["tiktok_sku_id"])

    await catat_judul_berubah(db, snapshots)
    for i in range(0, len(snapshots), 200):
        batch = [{**snap, "shop_id": shop_id} for snap in snapshots[i:i + 200]]
        stmt = pg_insert(TikTokStockSnapshot).values(batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=["tiktok_sku_id"],
            set_={
                "shop_id": stmt.excluded.shop_id,
                "tiktok_product_id": stmt.excluded.tiktok_product_id,
                "seller_sku":        stmt.excluded.seller_sku,
                "product_name":      stmt.excluded.product_name,
                "stock_qty":         stmt.excluded.stock_qty,
                "stock_committed":   stmt.excluded.stock_committed,
                "stock_available":   stmt.excluded.stock_available,
                "price":             stmt.excluded.price,
                "original_price":    stmt.excluded.original_price,
                # Penyegaran sebagian tidak melewati daftar per-status, jadi
                # status bisa kosong — jangan hapus yang sudah tersimpan.
                "status":            func.coalesce(stmt.excluded.status, TikTokStockSnapshot.status),
                "audit_reasons":     stmt.excluded.audit_reasons,
                # Tidak menghapus rincian lama bila respons kali ini tanpa gudang.
                "gudang":            func.coalesce(stmt.excluded.gudang, TikTokStockSnapshot.gudang),
                "fetched_at":        datetime.now(timezone.utc),
            },
        )
        await db.execute(stmt)


async def sync_tiktok_inventory(db: AsyncSession, shop_id: str) -> dict:
    client = await TikTokClient.from_db(db, shop_id)

    async with client:
        products, daftar_lengkap = await _fetch_all_products_lengkap(client)
        logger.info("TikTok inventory: %d products found (lengkap=%s)",
                    len(products), daftar_lengkap)
        snapshots, produk_terlihat, varian_terlihat, detail_gagal = \
            await _kumpulkan_baris(client, products)

    if not snapshots:
        return {
            "total_products": len(products),
            "total_skus":     0,
            "fetched_at":     datetime.now(timezone.utc).isoformat(),
        }

    await _simpan_baris(db, shop_id, snapshots)

    ditandai_hilang = None
    if daftar_lengkap:
        ditandai_hilang = await tandai_listing_hilang(
            db, TikTokStockSnapshot, shop_id=shop_id,
            kol_listing="tiktok_product_id", kol_varian="tiktok_sku_id",
            listing_terlihat=produk_terlihat, varian_terlihat=varian_terlihat,
        )

    await db.commit()

    return {
        "total_products": len(products),
        "total_skus":     len(snapshots),
        "detail_gagal":   detail_gagal,
        "daftar_lengkap": daftar_lengkap,
        "ditandai_tidak_ada": ditandai_hilang,
        "fetched_at":     datetime.now(timezone.utc).isoformat(),
    }


async def refresh_produk(db: AsyncSession, shop_id: str, product_ids: list[str]) -> dict:
    """Segarkan stok BEBERAPA produk saja (dipakai services/stok_terjual.py).

    Tidak pernah memanggil tandai_listing_hilang: daftarnya sengaja tidak
    lengkap, jadi produk yang tidak ikut disegarkan bukan berarti hilang.
    """
    if not product_ids:
        return {"produk": 0, "total_skus": 0}
    client = await TikTokClient.from_db(db, shop_id)
    async with client:
        snapshots, _, _, detail_gagal = await _kumpulkan_baris(
            client, [{"id": pid} for pid in product_ids])
    if snapshots:
        await _simpan_baris(db, shop_id, snapshots)
        await db.commit()
    return {"produk": len(product_ids), "total_skus": len(snapshots),
            "detail_gagal": detail_gagal}
