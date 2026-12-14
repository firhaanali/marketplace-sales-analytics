from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select, text

from config.database import get_db
from deps.auth import require_role
from config.logging_config import get_logger
from models.models import MasterSKU, MasterHPPHistory, OAuthToken, CleanSales
from repositories import promotion_repo, promotion_product_repo
from services.tiktok_promotion_sync import sync_tiktok_promotions
from services.galat import pesan_galat

logger = get_logger(__name__)


async def _connected_tiktok_shop_ids(db: AsyncSession) -> list[str]:
    """Inline copy untuk hindari circular import dengan services.tiktok_sync."""
    now = datetime.now(timezone.utc)
    rows = (
        await db.execute(
            select(OAuthToken).where(
                OAuthToken.marketplace == "tiktok",
                OAuthToken.is_active == True,
                OAuthToken.expires_at > now,
            ).order_by(OAuthToken.created_at, OAuthToken.id)
        )
    ).scalars().all()
    return [r.shop_id for r in rows]

router = APIRouter(prefix="/promotions", tags=["promotions"])

# Router ini terdaftar untuk SEMUA user yang login (main.py `_any_user`) karena
# halaman Promosi boleh dilihat viewer. Tapi mengubah promosi adalah tindakan
# yang menyentuh toko sungguhan — harga dan kepesertaan produk — jadi tiap
# endpoint TULIS menjaga rolenya sendiri. Tanpa ini viewer, yang seharusnya
# hanya melihat, bisa membuat dan menghapus promosi.
_staff = Depends(require_role("superadmin", "staff"))


TIPE_VALID = {"diskon", "flash_sale", "campaign", "voucher"}


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _compute_status(row) -> str:
    # is_active=False (toggle off manual oleh user) → treat sebagai berakhir
    # supaya tidak nyangkut di filter "Aktif". Konsisten dgn UX: user matikan
    # toggle = "saya tidak mau lihat ini di list aktif lagi".
    if not row.is_active:
        return "berakhir"
    now = datetime.now(timezone.utc)
    if _utc(row.berakhir_at) < now:
        return "berakhir"
    if _utc(row.mulai_at) > now:
        return "akan_datang"
    return "aktif"


def _compute_sisa_hari(row) -> int | None:
    now = datetime.now(timezone.utc)
    berakhir = _utc(row.berakhir_at)
    if berakhir < now:
        return None
    delta = berakhir - now
    return max(0, delta.days)


def _serialize(row) -> dict[str, Any]:
    return {
        "id":                  row.id,
        "nama":                row.nama,
        "tipe":                row.tipe,
        "marketplace":         row.marketplace,
        "diskon_pct":          float(row.diskon_pct)         if row.diskon_pct         is not None else None,
        "diskon_pct_max":      float(row.diskon_pct_max)     if row.diskon_pct_max     is not None else None,
        "diskon_nominal":      float(row.diskon_nominal)     if row.diskon_nominal     is not None else None,
        "diskon_nominal_max":  float(row.diskon_nominal_max) if row.diskon_nominal_max is not None else None,
        "komisi_pct":          float(row.komisi_pct)      if row.komisi_pct      is not None else 10.0,
        "mulai_at":            row.mulai_at.isoformat()   if row.mulai_at        else None,
        "berakhir_at":         row.berakhir_at.isoformat() if row.berakhir_at    else None,
        "notif_hari_sebelum":       row.notif_hari_sebelum,
        "keterangan":               row.keterangan,
        "min_belanja":              float(row.min_belanja)          if row.min_belanja          is not None else None,
        "kuota_penggunaan":         row.kuota_penggunaan,
        "batas_klaim_per_user":     row.batas_klaim_per_user,
        "is_active":                row.is_active,
        "external_id":              getattr(row, "external_id", None),
        "source":                   getattr(row, "source", "manual"),
        # Synced product list dari TikTok activity detail. Cuma berisi raw
        # TikTok product_id + price (belum di-map ke seller_sku lokal).
        "synced_products":          getattr(row, "synced_products", None) or [],
        "synced_products_count":    len(getattr(row, "synced_products", None) or []),
        "synced_products_at":       (
            row.synced_products_at.isoformat()
            if getattr(row, "synced_products_at", None) else None
        ),
        "created_at":          row.created_at.isoformat() if row.created_at      else None,
        "updated_at":          row.updated_at.isoformat() if row.updated_at      else None,
        "status":              _compute_status(row),
        "sisa_hari":           _compute_sisa_hari(row),
    }


def _parse_body(body: dict) -> dict:
    allowed = {
        "nama", "tipe", "marketplace",
        "diskon_pct", "diskon_pct_max", "diskon_nominal", "diskon_nominal_max", "komisi_pct",
        "mulai_at", "berakhir_at",
        "notif_hari_sebelum", "keterangan", "is_active",
        "min_belanja", "kuota_penggunaan", "batas_klaim_per_user",
    }
    data = {k: v for k, v in body.items() if k in allowed}

    if "tipe" in data and data["tipe"] not in TIPE_VALID:
        raise HTTPException(422, f"tipe harus salah satu dari: {', '.join(sorted(TIPE_VALID))}")

    for dt_col in ("mulai_at", "berakhir_at"):
        if dt_col in data and isinstance(data[dt_col], str):
            try:
                dt = datetime.fromisoformat(data[dt_col].replace("Z", "+00:00"))
                data[dt_col] = dt
            except ValueError:
                raise HTTPException(422, f"{dt_col} format tidak valid (gunakan ISO 8601)")

    if "mulai_at" in data and "berakhir_at" in data:
        mulai    = data["mulai_at"]
        berakhir = data["berakhir_at"]
        if isinstance(mulai, datetime) and isinstance(berakhir, datetime):
            if berakhir <= mulai:
                raise HTTPException(422, "berakhir_at harus setelah mulai_at")

    return data


@router.get("")
async def list_promotions(db: AsyncSession = Depends(get_db)):
    rows = await promotion_repo.get_all(db)
    return [_serialize(r) for r in rows]


@router.get("/expiring")
async def get_expiring_promotions(db: AsyncSession = Depends(get_db)):
    expiring = await promotion_repo.get_expiring(db)
    expired  = await promotion_repo.get_expired(db)
    return {
        "expiring": [_serialize(r) for r in expiring],
        "expired":  [_serialize(r) for r in expired],
        "count":    len(expiring),
    }


@router.post("", dependencies=[_staff])
async def create_promotion(body: dict, db: AsyncSession = Depends(get_db)):
    data = _parse_body(body)
    if "nama" not in data or not data["nama"]:
        raise HTTPException(422, "nama wajib diisi")
    if "mulai_at" not in data or "berakhir_at" not in data:
        raise HTTPException(422, "mulai_at dan berakhir_at wajib diisi")
    if "tipe" not in data:
        raise HTTPException(422, "tipe wajib diisi")
    row = await promotion_repo.create(db, data)
    return _serialize(row)


@router.put("/{promo_id}", dependencies=[_staff])
async def update_promotion(promo_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    existing = await promotion_repo.get_by_id(db, promo_id)
    if not existing:
        raise HTTPException(404, "Promo tidak ditemukan")
    data = _parse_body(body)
    row = await promotion_repo.update_(db, promo_id, data)
    return _serialize(row)


@router.delete("/{promo_id}", dependencies=[_staff])
async def delete_promotion(promo_id: int, db: AsyncSession = Depends(get_db)):
    existing = await promotion_repo.get_by_id(db, promo_id)
    if not existing:
        raise HTTPException(404, "Promo tidak ditemukan")
    await promotion_repo.delete_(db, promo_id)
    return {"ok": True}


@router.post("/sync-from-tiktok", dependencies=[_staff])
async def sync_from_tiktok(
    body: dict | None = None,
    db: AsyncSession = Depends(get_db),
):
    shop_id = (body or {}).get("shop_id")
    connected = await _connected_tiktok_shop_ids(db)
    if not connected:
        raise HTTPException(
            400,
            "Tidak ada shop TikTok yang terhubung. Hubungkan dulu di halaman Koneksi API.",
        )

    if shop_id:
        if shop_id not in connected:
            raise HTTPException(400, f"Shop {shop_id} tidak terhubung / token expired.")
    else:
        shop_id = connected[0]

    try:
        result = await sync_tiktok_promotions(db, shop_id)
    except ValueError as e:
        msg = str(e)
        if "permission" in msg.lower() or "scope" in msg.lower() or "unauthorized" in msg.lower():
            raise HTTPException(
                403,
                "TikTok app belum punya scope 'promotion'. Tambahkan scope di "
                "Partner Center → re-authorize toko, lalu coba lagi. "
                f"(detail: {msg[:200]})",
            )
        raise HTTPException(500, f"Gagal sync TikTok promo: {msg[:300]}")
    except Exception as e:
        logger.exception("Sync TikTok promo error")
        raise HTTPException(500, f"Gagal sync TikTok promo: {pesan_galat(e)[:300]}")

    return {"shop_id": shop_id, **result}


async def _get_promotion_or_404(db: AsyncSession, promo_id: int):
    promo = await promotion_repo.get_by_id(db, promo_id)
    if not promo:
        raise HTTPException(404, "Promo tidak ditemukan")
    return promo


async def _resolve_sku_info(db: AsyncSession, seller_sku: str) -> tuple[str | None, float | None]:
    from datetime import date

    sku_row = (
        await db.execute(
            select(MasterSKU).where(MasterSKU.seller_sku == seller_sku)
        )
    ).scalar_one_or_none()
    nama = sku_row.nama_produk if sku_row else None

    today = date.today()
    hpp_row = (
        await db.execute(
            select(MasterHPPHistory)
            .where(
                MasterHPPHistory.seller_sku == seller_sku,
                MasterHPPHistory.berlaku_dari <= today,
            )
            .order_by(MasterHPPHistory.berlaku_dari.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    hpp = float(hpp_row.hpp) if hpp_row else None

    return nama, hpp


@router.get("/{promo_id}/products")
async def list_products(promo_id: int, db: AsyncSession = Depends(get_db)):
    promo = await _get_promotion_or_404(db, promo_id)
    rows  = await promotion_product_repo.get_by_promotion(db, promo_id)
    campaign_komisi = float(promo.komisi_pct) if promo.komisi_pct is not None else 10.0
    products = [promotion_product_repo.serialize(r, campaign_komisi) for r in rows]
    return {
        "products": products,
        "summary":  promotion_product_repo.campaign_summary(products),
    }


@router.post("/{promo_id}/products", dependencies=[_staff])
async def add_product(promo_id: int, body: dict, db: AsyncSession = Depends(get_db)):
    promo = await _get_promotion_or_404(db, promo_id)

    seller_sku   = str(body.get("seller_sku", "")).strip()
    harga_normal = body.get("harga_normal")
    harga_promo  = body.get("harga_promo")

    if not seller_sku:
        raise HTTPException(422, "seller_sku wajib diisi")
    if harga_normal is None or harga_promo is None:
        raise HTTPException(422, "harga_normal dan harga_promo wajib diisi")
    if float(harga_promo) <= 0 or float(harga_normal) <= 0:
        raise HTTPException(422, "Harga harus lebih dari 0")
    if float(harga_promo) > float(harga_normal):
        raise HTTPException(422, "harga_promo tidak boleh lebih tinggi dari harga_normal")

    nama, hpp = await _resolve_sku_info(db, seller_sku)

    if hpp is None and body.get("hpp"):
        hpp = float(body["hpp"])

    komisi_override = body.get("komisi_pct")

    data = {
        "promotion_id": promo_id,
        "seller_sku":   seller_sku,
        "nama_produk":  body.get("nama_produk") or nama,
        "harga_normal": float(harga_normal),
        "harga_promo":  float(harga_promo),
        "komisi_pct":   float(komisi_override) if komisi_override is not None else None,
        "hpp":          hpp,
    }

    try:
        row = await promotion_product_repo.create(db, data)
    except Exception as e:
        if "uq_promo_product_sku" in str(e):
            raise HTTPException(409, f"SKU '{seller_sku}' sudah ada di campaign ini")
        raise

    campaign_komisi = float(promo.komisi_pct) if promo.komisi_pct is not None else 10.0
    return promotion_product_repo.serialize(row, campaign_komisi)


@router.put("/{promo_id}/products/{product_id}", dependencies=[_staff])
async def update_product(
    promo_id: int, product_id: int, body: dict, db: AsyncSession = Depends(get_db)
):
    promo   = await _get_promotion_or_404(db, promo_id)
    product = await promotion_product_repo.get_by_id(db, product_id)
    if not product or product.promotion_id != promo_id:
        raise HTTPException(404, "Produk tidak ditemukan dalam campaign ini")

    allowed = {"harga_normal", "harga_promo", "komisi_pct", "hpp", "nama_produk"}
    data = {k: v for k, v in body.items() if k in allowed}

    if "harga_promo" in data and "harga_normal" in data:
        if float(data["harga_promo"]) > float(data["harga_normal"]):
            raise HTTPException(422, "harga_promo tidak boleh lebih tinggi dari harga_normal")

    if "komisi_pct" in data and data["komisi_pct"] is None:
        data["komisi_pct"] = None

    row = await promotion_product_repo.update_(db, product_id, data)
    campaign_komisi = float(promo.komisi_pct) if promo.komisi_pct is not None else 10.0
    return promotion_product_repo.serialize(row, campaign_komisi)


@router.delete("/{promo_id}/products/{product_id}", dependencies=[_staff])
async def remove_product(
    promo_id: int, product_id: int, db: AsyncSession = Depends(get_db)
):
    product = await promotion_product_repo.get_by_id(db, product_id)
    if not product or product.promotion_id != promo_id:
        raise HTTPException(404, "Produk tidak ditemukan dalam campaign ini")
    await promotion_product_repo.delete_(db, product_id)
    return {"ok": True}


@router.get("/{promo_id}/synced-resolved")
async def resolve_synced_products(promo_id: int, db: AsyncSession = Depends(get_db)):
    promo = await _get_promotion_or_404(db, promo_id)

    synced = promo.synced_products or []
    if not synced:
        return {
            "promo_id":   promo_id,
            "synced_at":  promo.synced_products_at.isoformat() if promo.synced_products_at else None,
            "items":      [],
            "summary":    {
                "total_products": 0, "resolved_products": 0,
                "total_skus": 0, "resolved_skus": 0,
            },
        }

    product_ids: set[str] = set()
    sku_ids:     set[str] = set()
    for prod in synced:
        if not isinstance(prod, dict):
            continue
        pid = str(prod.get("tiktok_product_id") or "").strip()
        if pid:
            product_ids.add(pid)
        for s in (prod.get("skus") or []):
            if not isinstance(s, dict):
                continue
            sid = str(s.get("tiktok_sku_id") or "").strip()
            if sid:
                sku_ids.add(sid)

    # Lookup di clean_sales: pakai latest row per ID (paid_time DESC) supaya
    # product_name reflect data terbaru kalau seller pernah ganti nama produk.
    sku_map:     dict[str, dict] = {}
    product_map: dict[str, dict] = {}

    if sku_ids:
        rows = (await db.execute(
            select(
                CleanSales.tiktok_sku_id,
                CleanSales.seller_sku,
                CleanSales.product_name,
                CleanSales.variation,
            )
            .where(CleanSales.tiktok_sku_id.in_(list(sku_ids)))
            .order_by(CleanSales.paid_time.desc().nullslast())
        )).all()
        for r in rows:
            if r.tiktok_sku_id and r.tiktok_sku_id not in sku_map:
                sku_map[r.tiktok_sku_id] = {
                    "seller_sku":   r.seller_sku,
                    "product_name": r.product_name,
                    "variation":    r.variation,
                }

    if product_ids:
        rows = (await db.execute(
            select(
                CleanSales.tiktok_product_id,
                CleanSales.product_name,
            )
            .where(CleanSales.tiktok_product_id.in_(list(product_ids)))
            .order_by(CleanSales.paid_time.desc().nullslast())
        )).all()
        for r in rows:
            if r.tiktok_product_id and r.tiktok_product_id not in product_map:
                product_map[r.tiktok_product_id] = {
                    "product_name": r.product_name,
                }

    items = []
    resolved_products = 0
    total_skus = 0
    resolved_skus = 0

    for prod in synced:
        if not isinstance(prod, dict):
            continue
        pid = str(prod.get("tiktok_product_id") or "").strip()
        prod_info = product_map.get(pid) if pid else None

        enriched_skus = []
        for s in (prod.get("skus") or []):
            if not isinstance(s, dict):
                continue
            total_skus += 1
            sid = str(s.get("tiktok_sku_id") or "").strip()
            sku_info = sku_map.get(sid) if sid else None
            if sku_info:
                resolved_skus += 1
            enriched_skus.append({
                "tiktok_sku_id":     sid or None,
                "activity_price":    s.get("activity_price"),
                "quantity_limit":    s.get("quantity_limit"),
                "quantity_per_user": s.get("quantity_per_user"),
                "seller_sku":   sku_info["seller_sku"]   if sku_info else None,
                "product_name": sku_info["product_name"] if sku_info else None,
                "variation":    sku_info["variation"]    if sku_info else None,
                "resolved":     sku_info is not None,
            })

        is_resolved = prod_info is not None or any(s["resolved"] for s in enriched_skus)
        if is_resolved:
            resolved_products += 1

        product_name = None
        if prod_info:
            product_name = prod_info["product_name"]
        else:
            for s in enriched_skus:
                if s["product_name"]:
                    product_name = s["product_name"]
                    break

        items.append({
            "tiktok_product_id": pid or None,
            "activity_price":    prod.get("activity_price"),
            "quantity_limit":    prod.get("quantity_limit"),
            "quantity_per_user": prod.get("quantity_per_user"),
            "product_name":      product_name,
            "resolved":          is_resolved,
            "skus":              enriched_skus,
        })

    return {
        "promo_id":   promo_id,
        "synced_at":  promo.synced_products_at.isoformat() if promo.synced_products_at else None,
        "items":      items,
        "summary":    {
            "total_products":    len(items),
            "resolved_products": resolved_products,
            "total_skus":        total_skus,
            "resolved_skus":     resolved_skus,
        },
    }


_CAMPAIGN_ROWS_SQL = text("""
WITH expanded AS (
    SELECT (prod->>'tiktok_product_id') AS tpid,
           (prod->'activity_price'->>'amount')::numeric AS prod_price,
           CASE WHEN jsonb_array_length(COALESCE(prod->'skus', '[]'::jsonb)) > 0
                THEN prod->'skus' ELSE NULL END AS skus
    FROM promotions p, jsonb_array_elements(p.synced_products) prod
    WHERE p.id = :pid
),
sku_level AS (
    SELECT e.tpid,
           (s->>'tiktok_sku_id') AS tsku,
           (s->'activity_price'->>'amount')::numeric AS price
    FROM expanded e, jsonb_array_elements(e.skus) s
    WHERE e.skus IS NOT NULL
),
prod_level AS (
    SELECT e.tpid, NULL::text AS tsku, e.prod_price AS price
    FROM expanded e
    WHERE e.skus IS NULL
),
rws AS (
    SELECT ss.tiktok_product_id, ss.tiktok_sku_id, ss.seller_sku,
           ss.product_name, ss.stock_available, sl.price
    FROM sku_level sl
    JOIN tiktok_stock_snapshot ss ON ss.tiktok_sku_id = sl.tsku
    UNION ALL
    SELECT ss.tiktok_product_id, ss.tiktok_sku_id, ss.seller_sku,
           ss.product_name, ss.stock_available, pl.price
    FROM prod_level pl
    JOIN tiktok_stock_snapshot ss ON ss.tiktok_product_id = pl.tpid
)
SELECT r.tiktok_product_id, r.tiktok_sku_id, r.seller_sku, r.product_name,
       r.stock_available, r.price, h.hpp
FROM rws r
LEFT JOIN LATERAL (
    SELECT hpp FROM master_hpp_history mh
    WHERE mh.seller_sku = r.seller_sku AND mh.berlaku_dari <= CURRENT_DATE
    ORDER BY mh.berlaku_dari DESC LIMIT 1
) h ON true
ORDER BY r.product_name NULLS LAST, r.seller_sku;
""")


@router.get("/{promo_id}/campaign-rows")
async def campaign_rows(promo_id: int, db: AsyncSession = Depends(get_db)):
    promo = await _get_promotion_or_404(db, promo_id)
    if not (promo.synced_products or []):
        return {"promo_id": promo_id, "nama": promo.nama, "rows": [], "synced_at": None}

    result = (await db.execute(_CAMPAIGN_ROWS_SQL, {"pid": promo_id})).all()
    rows = []
    for r in result:
        price = float(r.price) if r.price is not None else None
        hpp   = float(r.hpp) if r.hpp is not None else None
        stok  = int(r.stock_available) if r.stock_available is not None else 0
        rows.append({
            "tiktok_product_id": r.tiktok_product_id,
            "tiktok_sku_id":     r.tiktok_sku_id,
            "seller_sku":        r.seller_sku,
            "product_name":      r.product_name,
            "stock":             stok,
            "in_stock":          stok > 0,
            "campaign_price":    price,
            "hpp":               hpp,
            "profit":            (price - hpp) if (price is not None and hpp is not None) else None,
        })
    return {
        "promo_id":  promo_id,
        "nama":      promo.nama,
        "synced_at": promo.synced_products_at.isoformat() if promo.synced_products_at else None,
        "rows":      rows,
    }


@router.post("/dari-template", dependencies=[_staff])
async def simpan_dari_template(body: dict, db: AsyncSession = Depends(get_db)):
    """Catat campaign platform yang didaftarkan lewat Campaign Builder (tidak terbaca lewat API) beserta harga
    tiap SKU, supaya kepesertaan & periode tersimpan dan dinilai /report/promo-effectiveness.
    Nama + tanggal mulai yang sama = catatan yang sama: produknya diganti (unggah ulang template)."""
    from sqlalchemy import delete
    from models.models import Promotion, PromotionProduct
    data = _parse_body({k: body.get(k) for k in ("nama", "tipe", "mulai_at", "berakhir_at", "komisi_pct")
                        if body.get(k) is not None})
    if not data.get("nama") or "mulai_at" not in data or "berakhir_at" not in data:
        raise HTTPException(422, "nama, mulai_at, dan berakhir_at wajib diisi")
    data.setdefault("tipe", "campaign")
    items = [i for i in (body.get("items") or []) if i.get("seller_sku") and i.get("harga_promo")]
    if not items:
        raise HTTPException(422, "Tidak ada SKU berharga untuk dicatat")
    if len(items) > 5000:
        raise HTTPException(413, "Terlalu banyak SKU")
    promo = (await db.execute(select(Promotion).where(
        Promotion.source == "manual", Promotion.marketplace == "tiktok", Promotion.nama == data["nama"],
        Promotion.mulai_at == data["mulai_at"]))).scalar_one_or_none()
    if promo is None:
        promo = Promotion(**data, marketplace="tiktok", source="manual",
                          keterangan="Dicatat dari Campaign Builder (campaign platform tidak terbaca lewat API)")
        db.add(promo)
        await db.flush()
    else:
        promo.berakhir_at, promo.tipe = data["berakhir_at"], data["tipe"]
        await db.execute(delete(PromotionProduct).where(PromotionProduct.promotion_id == promo.id))
    unik: dict[str, dict] = {}
    for i in items:
        unik[str(i["seller_sku"]).strip()] = i
    for sku, i in unik.items():
        db.add(PromotionProduct(
            promotion_id=promo.id, seller_sku=sku, nama_produk=(i.get("nama_produk") or None),
            harga_normal=float(i.get("harga_normal") or i["harga_promo"]), harga_promo=float(i["harga_promo"]),
            hpp=float(i["hpp"]) if i.get("hpp") else None))
    await db.commit()
    return {"id": promo.id, "nama": promo.nama, "sku": len(unik)}
