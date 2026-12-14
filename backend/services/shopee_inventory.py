from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from config.logging_config import get_logger
from models.models import ShopeeStockSnapshot
from services.shopee_client import ShopeeClient
from services.snapshot_prune import tandai_listing_hilang

logger = get_logger(__name__)


ITEM_LIST_PATH       = "/api/v2/product/get_item_list"
ITEM_BASE_INFO_PATH  = "/api/v2/product/get_item_base_info"
MODEL_LIST_PATH      = "/api/v2/product/get_model_list"

PAGE_SIZE = 100
ITEM_BATCH_SIZE = 50


def _to_float(v) -> float | None:
    if v in (None, "", 0, "0"):
        return None
    try:
        f = float(v)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _parse_shopee_price(obj: dict) -> tuple[float | None, float | None]:
    pi = obj.get("price_info")
    if isinstance(pi, list) and pi:
        first = pi[0] if isinstance(pi[0], dict) else {}
        return _to_float(first.get("current_price")), _to_float(first.get("original_price"))
    if isinstance(pi, dict):
        return _to_float(pi.get("current_price")), _to_float(pi.get("original_price"))
    return None, None


async def _fetch_all_item_ids_lengkap(client: ShopeeClient) -> tuple[dict[int, str], bool]:
    """List semua item_id di shop + status-nya. Fetch NORMAL (aktif) dan
    UNLIST (nonaktif) supaya halaman Harga Jual bisa filter aktif/nonaktif.
    Return: {item_id: status}."""
    status_by_id: dict[int, str] = {}
    lengkap = True
    # BANNED & REVIEWING ikut diambil: tanpa keduanya kita BUTA kalau Shopee
    # membekukan listing — persis kebutaan yang membuat Dahlia menggantung
    # berbulan-bulan di TikTok tanpa ketahuan.
    for item_status in ("NORMAL", "UNLIST", "BANNED", "REVIEWING"):
        offset = 0
        safety_loop = 100
        while safety_loop > 0:
            safety_loop -= 1
            try:
                data = await client._get(ITEM_LIST_PATH, {
                    "offset":      offset,
                    "page_size":   PAGE_SIZE,
                    "item_status": item_status,
                })
            except Exception as e:
                logger.warning("Shopee item_list (%s) gagal: %s", item_status, e)
                lengkap = False
                break

            result = data.get("response", {})
            items = result.get("item") or []
            if not items:
                break

            for it in items:
                iid = it.get("item_id")
                if iid:
                    status_by_id[int(iid)] = item_status

            if not result.get("has_next_page", False):
                break
            offset = result.get("next_offset", offset + PAGE_SIZE)
            await asyncio.sleep(0.3)
        else:
            lengkap = False   # safety_loop habis — daftar terpotong

    return status_by_id, lengkap


async def _fetch_items_base_info(client: ShopeeClient, item_ids: list[int]) -> dict[int, dict]:
    info_by_id: dict[int, dict] = {}
    for i in range(0, len(item_ids), ITEM_BATCH_SIZE):
        batch = item_ids[i:i + ITEM_BATCH_SIZE]
        try:
            data = await client._get(ITEM_BASE_INFO_PATH, {
                "item_id_list": ",".join(map(str, batch)),
            })
        except Exception as e:
            logger.warning("Shopee item_base_info gagal batch: %s", e)
            continue

        for item in data.get("response", {}).get("item_list", []):
            iid = item.get("item_id")
            if iid:
                info_by_id[int(iid)] = {
                    "name":      item.get("item_name") or "",
                    "has_model": bool(item.get("has_model")),
                    "item_sku":  item.get("item_sku") or "",
                    "price_info": item.get("price_info"),
                    # Stok item TANPA varian ada di sini (bukan di model_list).
                    "stock_info_v2": item.get("stock_info_v2"),
                }
        await asyncio.sleep(0.3)
    return info_by_id


async def _fetch_models_for_item(client: ShopeeClient, item_id: int) -> list[dict] | None:
    """Get list model (variants) untuk satu item dengan stock per model.
    None bila gagal — dibedakan dari 'tidak punya model' supaya kegagalan
    tidak ditulis sebagai stok 0."""
    try:
        data = await client._get(MODEL_LIST_PATH, {"item_id": item_id})
    except Exception as e:
        logger.warning("Shopee model_list item=%d gagal: %s", item_id, e)
        return None

    return data.get("response", {}).get("model") or []


async def _kumpulkan_baris(
    client: ShopeeClient, item_ids: list[int], status_by_id: dict[int, str],
) -> tuple[list[dict], dict[str, set[str]], int]:
    snapshots: list[dict] = []
    varian_terlihat: dict[str, set[str]] = {}
    gagal_dibaca = 0

    info_by_id = await _fetch_items_base_info(client, item_ids)

    for item_id in item_ids:
        if item_id not in info_by_id:
            # Batch info gagal: tanpa info, item dikira tanpa varian dan
            # stoknya tertulis 0. Angka terakhir dibiarkan.
            gagal_dibaca += 1
            continue
        info = info_by_id[item_id]
        product_name = info.get("name") or ""
        item_sku = info.get("item_sku") or None
        has_model = info.get("has_model", False)
        item_status = status_by_id.get(item_id)

        if has_model:
            models = await _fetch_models_for_item(client, item_id)
            await asyncio.sleep(0.2)
            if models is None:
                gagal_dibaca += 1
                continue

            for m in models:
                model_id = m.get("model_id")
                if not model_id:
                    continue
                varian_terlihat.setdefault(str(item_id), set()).add(str(model_id))

                stock_qty = 0
                stock_reserved = 0
                stock_info = m.get("stock_info_v2") or {}
                summary = stock_info.get("summary_info") or {}
                if summary:
                    stock_qty = int(summary.get("total_available_stock") or 0)
                    stock_reserved = int(summary.get("total_reserved_stock") or 0)
                elif m.get("stock_info"):
                    for s in (m.get("stock_info") or []):
                        stock_qty += int(s.get("current_stock") or 0)

                price, original_price = _parse_shopee_price(m)
                snapshots.append({
                    "shopee_model_id":  int(model_id),
                    "shopee_item_id":   int(item_id),
                    "seller_sku":       m.get("model_sku") or item_sku,
                    "product_name":     product_name[:200],
                    "stock_qty":        stock_qty,
                    "stock_reserved":   stock_reserved,
                    "stock_available":  max(0, stock_qty - stock_reserved),
                    "price":            price,
                    "original_price":   original_price,
                    "status":           item_status,
                })
        else:
            # Item tanpa varian: stok di stock_info_v2 dari base info.
            # Dulu selalu ditulis 0 ("MVP: assume 0"), sehingga setiap
            # produk tanpa varian tampil HABIS di Shopee. Bila stoknya
            # tidak terbaca, kolom stok tidak ditimpa (lihat upsert).
            summary = (info.get("stock_info_v2") or {}).get("summary_info") or {}
            dikenal = bool(summary)
            qty = int(summary.get("total_available_stock") or 0)
            reserved = int(summary.get("total_reserved_stock") or 0)
            varian_terlihat.setdefault(str(item_id), set()).add(str(item_id))
            price, original_price = _parse_shopee_price(info)
            snapshots.append({
                "shopee_model_id":  int(item_id),
                "shopee_item_id":   int(item_id),
                "seller_sku":       item_sku,
                "product_name":     product_name[:200],
                "stock_qty":        qty,
                "stock_reserved":   reserved,
                "stock_available":  max(0, qty - reserved),
                "price":            price,
                "original_price":   original_price,
                "status":           item_status,
                "_stok_dikenal":    dikenal,
            })

    return snapshots, varian_terlihat, gagal_dibaca


async def _simpan_baris(db: AsyncSession, shop_id: str, snapshots: list[dict]) -> int:
    """Upsert baris snapshot. Tidak commit.

    Baris yang stoknya tidak terbaca masuk dengan 0 bila baru, tapi TIDAK
    menimpa stok yang sudah tersimpan.
    """
    missing = [s["shopee_model_id"] for s in snapshots if not s.get("seller_sku")]
    if missing:
        logger.info("Shopee: %d SKU tanpa seller_sku", len(missing))

    stok_dikenal, stok_tak_dikenal = [], []
    for snap in snapshots:
        (stok_dikenal if snap.pop("_stok_dikenal", True) else stok_tak_dikenal).append(snap)
    for kelompok, tulis_stok in ((stok_dikenal, True), (stok_tak_dikenal, False)):
        for i in range(0, len(kelompok), 200):
            batch = [{**snap, "shop_id": shop_id} for snap in kelompok[i:i + 200]]
            stmt = pg_insert(ShopeeStockSnapshot).values(batch)
            kolom = {
                "shop_id": stmt.excluded.shop_id,
                "shopee_item_id":   stmt.excluded.shopee_item_id,
                "seller_sku":       stmt.excluded.seller_sku,
                "product_name":     stmt.excluded.product_name,
                "price":            stmt.excluded.price,
                "original_price":   stmt.excluded.original_price,
                # Penyegaran sebagian tidak melewati daftar per-status, jadi
                # status bisa kosong — jangan hapus yang sudah tersimpan.
                "status":           func.coalesce(stmt.excluded.status, ShopeeStockSnapshot.status),
                "fetched_at":       datetime.now(timezone.utc),
            }
            if tulis_stok:
                kolom.update({
                    "stock_qty":        stmt.excluded.stock_qty,
                    "stock_reserved":   stmt.excluded.stock_reserved,
                    "stock_available":  stmt.excluded.stock_available,
                })
            stmt = stmt.on_conflict_do_update(index_elements=["shopee_model_id"], set_=kolom)
            await db.execute(stmt)
    return len(stok_tak_dikenal)


async def sync_shopee_inventory(db: AsyncSession, shop_id: str) -> dict:
    client = await ShopeeClient.from_db(db, shop_id)

    async with client:
        status_by_id, daftar_lengkap = await _fetch_all_item_ids_lengkap(client)
        item_ids = list(status_by_id.keys())
        logger.info("Shopee inventory: %d items found", len(item_ids))
        if not item_ids:
            return {
                "total_items": 0,
                "total_skus":  0,
                "fetched_at":  datetime.now(timezone.utc).isoformat(),
            }
        snapshots, varian_terlihat, gagal_dibaca = await _kumpulkan_baris(
            client, item_ids, status_by_id)

    if not snapshots:
        return {
            "total_items": len(item_ids),
            "total_skus":  0,
            "fetched_at":  datetime.now(timezone.utc).isoformat(),
        }

    stok_tak_terbaca = await _simpan_baris(db, shop_id, snapshots)

    ditandai_hilang = None
    if daftar_lengkap:
        ditandai_hilang = await tandai_listing_hilang(
            db, ShopeeStockSnapshot, shop_id=shop_id,
            kol_listing="shopee_item_id", kol_varian="shopee_model_id",
            listing_terlihat={str(i) for i in item_ids},
            varian_terlihat=varian_terlihat,
        )

    await db.commit()

    return {
        "total_items": len(item_ids),
        "total_skus":  len(snapshots),
        "gagal_dibaca": gagal_dibaca,
        "stok_tak_terbaca": stok_tak_terbaca,
        "daftar_lengkap": daftar_lengkap,
        "ditandai_tidak_ada": ditandai_hilang,
        "fetched_at":  datetime.now(timezone.utc).isoformat(),
    }


async def refresh_item(db: AsyncSession, shop_id: str, item_ids: list[int]) -> dict:
    """Segarkan stok BEBERAPA item saja (dipakai services/stok_terjual.py).

    Tidak pernah memanggil tandai_listing_hilang: daftarnya sengaja tidak
    lengkap, jadi item yang tidak ikut disegarkan bukan berarti hilang.
    """
    if not item_ids:
        return {"item": 0, "total_skus": 0}
    client = await ShopeeClient.from_db(db, shop_id)
    async with client:
        snapshots, _, gagal_dibaca = await _kumpulkan_baris(client, item_ids, {})
    if snapshots:
        await _simpan_baris(db, shop_id, snapshots)
        await db.commit()
    return {"item": len(item_ids), "total_skus": len(snapshots),
            "gagal_dibaca": gagal_dibaca}
