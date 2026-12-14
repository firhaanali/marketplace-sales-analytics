from datetime import datetime, timezone

from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from models.models import PromotionProduct


def _compute_viability(
    harga_promo: float,
    hpp: float | None,
    komisi_pct: float,
) -> dict:
    net = round(harga_promo * (1 - komisi_pct / 100), 2)

    if hpp is None:
        return {
            "net_setelah_komisi": net,
            "laba_per_unit":      None,
            "margin_pct":         None,
            "status":             "no_hpp",
        }

    laba   = round(net - hpp, 2)
    margin = round(laba / harga_promo * 100, 2) if harga_promo > 0 else 0.0

    if laba < 0:
        status = "rugi"
    elif margin < 5:
        status = "impas"
    else:
        status = "untung"

    return {
        "net_setelah_komisi": net,
        "laba_per_unit":      laba,
        "margin_pct":         margin,
        "status":             status,
    }


async def get_by_promotion(
    db: AsyncSession,
    promotion_id: int,
) -> list[PromotionProduct]:
    return (
        await db.execute(
            select(PromotionProduct)
            .where(PromotionProduct.promotion_id == promotion_id)
            .order_by(PromotionProduct.seller_sku)
        )
    ).scalars().all()


async def get_by_id(
    db: AsyncSession,
    product_id: int,
) -> PromotionProduct | None:
    return (
        await db.execute(
            select(PromotionProduct).where(PromotionProduct.id == product_id)
        )
    ).scalar_one_or_none()


async def create(
    db: AsyncSession,
    data: dict,
) -> PromotionProduct:
    obj = PromotionProduct(**data)
    db.add(obj)
    await db.commit()
    await db.refresh(obj)
    return obj


async def update_(
    db: AsyncSession,
    product_id: int,
    data: dict,
) -> PromotionProduct | None:
    data["updated_at"] = datetime.now(timezone.utc)
    await db.execute(
        update(PromotionProduct)
        .where(PromotionProduct.id == product_id)
        .values(**data)
    )
    await db.commit()
    return await get_by_id(db, product_id)


async def delete_(db: AsyncSession, product_id: int) -> None:
    await db.execute(
        delete(PromotionProduct).where(PromotionProduct.id == product_id)
    )
    await db.commit()


def serialize(row: PromotionProduct, campaign_komisi_pct: float) -> dict:
    komisi = float(row.komisi_pct) if row.komisi_pct is not None else campaign_komisi_pct
    hpp    = float(row.hpp) if row.hpp is not None else None
    harga_promo   = float(row.harga_promo)
    harga_normal  = float(row.harga_normal)

    viability = _compute_viability(harga_promo, hpp, komisi)

    return {
        "id":                   row.id,
        "promotion_id":         row.promotion_id,
        "seller_sku":           row.seller_sku,
        "nama_produk":          row.nama_produk,
        "harga_normal":         harga_normal,
        "harga_promo":          harga_promo,
        "diskon_pct":           round((harga_normal - harga_promo) / harga_normal * 100, 1)
                                if harga_normal > 0 else 0.0,
        "komisi_pct":           komisi,
        "komisi_override":      row.komisi_pct is not None,
        "hpp":                  hpp,
        "net_setelah_komisi":   viability["net_setelah_komisi"],
        "laba_per_unit":        viability["laba_per_unit"],
        "margin_pct":           viability["margin_pct"],
        "status":               viability["status"],
        "created_at":           row.created_at.isoformat() if row.created_at else None,
        "updated_at":           row.updated_at.isoformat() if row.updated_at else None,
    }


def campaign_summary(products_serialized: list[dict]) -> dict:
    total   = len(products_serialized)
    untung  = sum(1 for p in products_serialized if p["status"] == "untung")
    impas   = sum(1 for p in products_serialized if p["status"] == "impas")
    rugi    = sum(1 for p in products_serialized if p["status"] == "rugi")
    no_hpp  = sum(1 for p in products_serialized if p["status"] == "no_hpp")

    margins = [p["margin_pct"] for p in products_serialized if p["margin_pct"] is not None]
    avg_margin = round(sum(margins) / len(margins), 2) if margins else None

    return {
        "total":      total,
        "untung":     untung,
        "impas":      impas,
        "rugi":       rugi,
        "no_hpp":     no_hpp,
        "avg_margin": avg_margin,
    }
