from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession


# Produk dengan velocity di bawah ini = slow-mover: jangan didorong restock
# agresif (modal mengendap). Tetap tampil tapi urgensi ditahan di "low".
SLOW_MOVER_MO = 2.0

def _urgency(days_left: float, vel_mo: float, lead: int, safety: int) -> str:
    if vel_mo < SLOW_MOVER_MO:
        return "low"           # slow-mover: tak mendesak walau stok habis
    if days_left <= lead:
        return "high"          # fast-seller bisa habis sebelum stok baru datang
    if days_left <= lead + safety:
        return "medium"
    return "low"


async def compute_restock(
    db: AsyncSession,
    lead_time_days: int = 14,
    coverage_days: int = 45,
    safety_days: int = 7,
    include_all: bool = False,
    limit: int = 200,
) -> dict:
    from sqlalchemy import select
    from models.models import MasterSKU
    from services.hpp_lookup import get_hpp_bulk
    from services.stock_sync import _kunci
    from services.stok_efektif import kecepatan, muat, pre_order

    data, _ = await muat(db)
    velo = await kecepatan(db, 60)
    # Produk pre-order dibuat setelah dipesan: stok listingnya kuota, bukan barang di
    # gudang. Mayoritas pre-order → bukan "restock", tapi "N unit menunggu dibuat".
    po = await pre_order(db, 60)

    name_rows = (await db.execute(select(MasterSKU.seller_sku, MasterSKU.nama_produk))).all()
    short_name = {_kunci(s): n for s, n in name_rows if n and _kunci(s)}

    today = datetime.now(timezone.utc).date()
    laku = [s for s in data.values() if s.stok is not None and velo.get(s.sku, 0) > 0]
    hpp_map = await get_hpp_bulk(db, [(s.tampil, today) for s in laku])

    out = []
    for s in laku:
        qty_mo = velo[s.sku]
        vel_day = qty_mo / 30.0
        stock = s.stok
        days_left = round(stock / vel_day, 1) if vel_day > 0 else None
        reorder_point = vel_day * (lead_time_days + safety_days)
        target_stock = vel_day * coverage_days
        reorder_qty = max(0, math.ceil(target_stock - stock))
        p = po.get(s.sku) or {}
        is_po = bool(p.get("qty")) and p["po"] / p["qty"] >= 0.5
        tunggu = int(p.get("tunggu") or 0)
        needs = (not is_po) and stock <= reorder_point and qty_mo >= 1.0
        if not needs and not include_all and not (is_po and tunggu > 0):
            continue
        if is_po:
            reorder_qty = 0
        hpp = hpp_map.get((s.tampil, today))
        out.append({
            "canonical_sku": s.tampil,
            "product_name": short_name.get(s.sku) or s.nama,
            "stock": stock,
            "stock_source": s.sumber,
            "qty_mo": round(qty_mo, 1),
            "vel_day": round(vel_day, 2),
            "days_left": days_left,
            "reorder_qty": reorder_qty,
            "hpp": hpp,
            "reorder_value": round(reorder_qty * hpp) if hpp else None,
            "urgency": ("low" if is_po else
                        _urgency(days_left, qty_mo, lead_time_days, safety_days) if days_left is not None else "low"),
            "needs_restock": needs,
            "pre_order": is_po,
            "pre_order_pct": round(p["po"] / p["qty"] * 100) if p.get("qty") else 0,
            "menunggu_dibuat": tunggu if is_po else 0,
            "stock_per_mp": s.per_mp,
        })

    _rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda r: (r["pre_order"], _rank.get(r["urgency"], 3), -r["qty_mo"],
                            r["days_left"] if r["days_left"] is not None else 1e9))

    return {
        "items": out[:limit],
        "total": sum(1 for r in out if not r["pre_order"]),
        "by_urgency": {
            "high": sum(1 for r in out if r["urgency"] == "high" and not r["pre_order"]),
            "medium": sum(1 for r in out if r["urgency"] == "medium" and not r["pre_order"]),
            "low": sum(1 for r in out if r["urgency"] == "low" and not r["pre_order"]),
        },
        "pre_order": {"sku": sum(1 for r in out if r["pre_order"]),
                      "menunggu_dibuat": sum(r["menunggu_dibuat"] for r in out)},
        "reorder_value_total": sum(r["reorder_value"] or 0 for r in out),
        "params": {"lead_time_days": lead_time_days, "coverage_days": coverage_days,
                   "safety_days": safety_days},
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
