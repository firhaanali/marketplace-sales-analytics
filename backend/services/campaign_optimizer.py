from __future__ import annotations
import math
from datetime import datetime
from io import BytesIO
from typing import Literal, Optional
from dataclasses import dataclass

import pandas as pd
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


CampaignStrategy = Literal["aggressive", "balanced", "conservative"]
CampaignType     = Literal["flash_sale", "voucher_boost", "custom"]

# Default fee assumption — DIUKUR dari pesanan cair TikTok 120 hari (17 Nov 2026, n=954, `/report/distribusi-fee`):
#   total potongan tertimbang 35,3%; persentil 90 = 40,8%, persentil 95 = 42,3%.
#   Platform (komisi + dinamis + cashback + proses) median 19,9%, p95 25,3%; afiliasi 15% (92,6% pesanan).
# Campaign datang tak terduga (malam, live kreator), jadi harga aman memakai potongan ~persentil 95:
# platform 27% + afiliasi 15% = 42%. (Dulu 16% + 15% = 31% dari pengukuran lama ±28% — meleset ±11 poin.)
DEFAULT_PLATFORM_FEE_PCT  = 27.0
DEFAULT_AFFILIATE_FEE_PCT = 15.0
# Cadangan voucher toko yg nempel DI ATAS harga campaign (chat, follower, ulasan,
# pembeli berulang, dll). Mengurangi net_sales di bawah harga yg di-set seller.
# Default ~6% = total voucher aktif user (~10rb di harga ~165rb).
DEFAULT_VOUCHER_PCT = 6.0


@dataclass
class SKUSuggestion:
    product_id        : str
    product_name      : str
    sku_id            : str
    seller_sku        : str
    stock             : int
    hpp               : Optional[int]
    l30d_min_price    : Optional[int]
    l30d_qty          : int
    suggested_price   : Optional[int]
    margin_pct        : Optional[float]
    gross_margin_pct  : Optional[float]
    fee_pct           : float
    voucher_pct       : float
    est_settlement    : Optional[int]
    max_net_margin_pct: Optional[float]
    verdict           : str               # Strong Join / Join / Borderline / Jangan Ikut / Skip / Not Eligible
    reason            : str


async def fetch_sku_pool(db: AsyncSession, l30d_percentile: float = 0.75) -> list[dict]:
    p = max(0.0, min(1.0, l30d_percentile))
    rows = (await db.execute(text("""
        WITH current_hpp AS (
            SELECT DISTINCT ON (seller_sku) seller_sku, hpp::int AS hpp_now
            FROM master_hpp_history
            ORDER BY seller_sku, berlaku_dari DESC
        ),
        l30d AS (
            SELECT
                seller_sku,
                PERCENTILE_CONT(:l30d_pct) WITHIN GROUP (
                    ORDER BY net_sales::numeric / NULLIF(quantity, 0)
                )::int                                              AS l30d_min,
                SUM(quantity)::int                                  AS l30d_qty
            FROM clean_sales
            WHERE marketplace = 'tiktok'
              AND paid_time > NOW() - INTERVAL '30 days'
              AND settlement_status = 'lunas'
              AND is_fake_order = false
              AND quantity > 0
              AND net_sales > 0
            GROUP BY seller_sku
        )
        SELECT
            s.tiktok_product_id   AS product_id,
            s.product_name        AS product_name,
            s.tiktok_sku_id       AS sku_id,
            s.seller_sku          AS seller_sku,
            COALESCE(s.stock_available, s.stock_qty, 0) AS stock,
            h.hpp_now             AS hpp,
            l.l30d_min            AS l30d_min_price,
            COALESCE(l.l30d_qty, 0) AS l30d_qty
        FROM tiktok_stock_snapshot s
        LEFT JOIN current_hpp h ON h.seller_sku = s.seller_sku
        LEFT JOIN l30d        l ON l.seller_sku = s.seller_sku
        WHERE s.seller_sku IS NOT NULL
          AND s.status = 'ACTIVATE'   -- hanya produk aktif (jangan ikutkan nonaktif/deleted)
    """), {"l30d_pct": p})).mappings().all()
    return [dict(r) for r in rows]


def compute_suggestion(
    row               : dict,
    strategy          : CampaignStrategy,
    min_margin_pct    : float,
    min_stock         : int,
    platform_fee_pct  : float = DEFAULT_PLATFORM_FEE_PCT,
    affiliate_fee_pct : float = DEFAULT_AFFILIATE_FEE_PCT,
    voucher_pct       : float = DEFAULT_VOUCHER_PCT,
    require_l30d      : bool  = True,
) -> SKUSuggestion:
    seller_sku  = row["seller_sku"]
    product_id  = str(row["product_id"])
    sku_id      = str(row["sku_id"])
    name        = row["product_name"] or ""
    stock       = int(row["stock"] or 0)
    hpp         = row["hpp"]
    l30d_min    = row["l30d_min_price"]
    l30d_qty    = int(row["l30d_qty"] or 0)

    fee_pct     = max(0.0, platform_fee_pct) + max(0.0, affiliate_fee_pct)
    voucher_pct = max(0.0, voucher_pct)
    cut_pct     = fee_pct + voucher_pct

    base = dict(
        product_id=product_id, product_name=name, sku_id=sku_id,
        seller_sku=seller_sku, stock=stock, hpp=hpp,
        l30d_min_price=l30d_min, l30d_qty=l30d_qty,
        fee_pct=round(fee_pct, 1), voucher_pct=round(voucher_pct, 1),
    )

    def _net_margin(p: Optional[int]) -> Optional[float]:
        if not p or p <= 0 or not hpp:
            return None
        return (p * (1 - cut_pct / 100) - hpp) / p * 100

    def _settlement(p: Optional[int]) -> Optional[int]:
        if not p or p <= 0:
            return None
        return int(round(p * (1 - cut_pct / 100)))

    if stock < min_stock:
        return SKUSuggestion(**base, suggested_price=None, margin_pct=None,
            gross_margin_pct=None, est_settlement=None, max_net_margin_pct=None,
            verdict="Skip", reason=f"Stok {stock} < min {min_stock}")
    if not hpp or hpp <= 0:
        return SKUSuggestion(**base, suggested_price=None, margin_pct=None,
            gross_margin_pct=None, est_settlement=None, max_net_margin_pct=None,
            verdict="Not Eligible", reason="HPP belum diset di Master Data")
    if not l30d_min or l30d_min <= 0:
        if require_l30d:
            return SKUSuggestion(**base, suggested_price=None, margin_pct=None,
                gross_margin_pct=None, est_settlement=None, max_net_margin_pct=None,
                verdict="Skip", reason="Tidak ada penjualan 30 hari terakhir")

    # Pricing — harga campaign WAJIB lebih rendah dari L30D (buffer 1000)
    buffer      = 1000
    upper_bound = (l30d_min - buffer) if l30d_min else int(hpp * 2.5)

    max_net_margin = _net_margin(upper_bound)

    denom = 1 - (cut_pct + min_margin_pct) / 100
    if denom <= 0:
        # Fee + voucher + target margin >= 100% → mustahil profit di harga berapapun.
        return SKUSuggestion(**base, suggested_price=None, margin_pct=None,
            gross_margin_pct=None, est_settlement=None,
            max_net_margin_pct=round(max_net_margin, 1) if max_net_margin is not None else None,
            verdict="Jangan Ikut",
            reason=f"Potongan {cut_pct:.0f}% + margin min {min_margin_pct:.0f}% ≥ 100%, mustahil profit")
    floor_price = math.ceil(hpp / denom)

    if floor_price >= upper_bound:
        # L30D sudah terlalu rendah: di harga campaign maks pun margin net < minimum.
        if max_net_margin is not None and max_net_margin < 0:
            reason = (f"RUGI: di harga campaign maks (Rp {upper_bound:,}) margin net "
                      f"{max_net_margin:.1f}%, HPP + potongan {cut_pct:.0f}% > harga jual")
        else:
            reason = (f"L30D terlalu rendah: margin net maks hanya "
                      f"{(max_net_margin or 0):.1f}% (< min {min_margin_pct:.0f}%)")
        return SKUSuggestion(**base, suggested_price=None, margin_pct=None,
            gross_margin_pct=None, est_settlement=None,
            max_net_margin_pct=round(max_net_margin, 1) if max_net_margin is not None else None,
            verdict="Jangan Ikut", reason=reason)

    if strategy == "aggressive":
        price = floor_price
    elif strategy == "conservative":
        price = max(floor_price, int(upper_bound * 0.97))
    else:
        price = (floor_price + upper_bound) // 2

    price = (price // 100) * 100
    if price >= upper_bound:
        price = upper_bound - 100
    if price < floor_price:
        price = floor_price

    net_margin   = _net_margin(price) or 0.0
    gross_margin = ((price - hpp) / price) * 100 if price > 0 else 0.0

    if net_margin < 0:
        verdict = "Jangan Ikut"
        reason  = f"RUGI: margin net {net_margin:.1f}% setelah potongan {cut_pct:.0f}%"
    elif l30d_qty >= 10 and net_margin >= min_margin_pct + 5:
        verdict = "Strong Join"
        reason  = f"Penjualan tinggi ({l30d_qty}) + margin net {net_margin:.1f}%"
    elif l30d_qty >= 5 or net_margin >= min_margin_pct + 10:
        verdict = "Join"
        reason  = f"Penjualan {l30d_qty} qty, margin net {net_margin:.1f}%"
    else:
        verdict = "Borderline"
        reason  = f"Penjualan rendah ({l30d_qty}) atau margin net tipis ({net_margin:.1f}%)"

    return SKUSuggestion(
        **base, suggested_price=price,
        margin_pct=round(net_margin, 1),
        gross_margin_pct=round(gross_margin, 1),
        est_settlement=_settlement(price),
        max_net_margin_pct=round(max_net_margin, 1) if max_net_margin is not None else None,
        verdict=verdict, reason=reason,
    )


def rank_suggestions(suggestions: list[SKUSuggestion]) -> list[SKUSuggestion]:
    order = {"Strong Join": 0, "Join": 1, "Borderline": 2, "Jangan Ikut": 3, "Skip": 4, "Not Eligible": 5}
    return sorted(suggestions, key=lambda s: (order.get(s.verdict, 9), -s.l30d_qty))


def build_excel(
    suggestions    : list[SKUSuggestion],
    campaign_name  : str,
    only_eligible  : bool = True,
) -> BytesIO:
    if only_eligible:
        items = [s for s in suggestions if s.verdict in ("Strong Join", "Join", "Borderline")]
    else:
        items = suggestions

    import_rows = []
    for s in items:
        if s.suggested_price is None:
            continue
        retail = s.l30d_min_price or (s.hpp * 2 if s.hpp else 0)
        upper  = (s.l30d_min_price - 1000) if s.l30d_min_price else 0
        import_rows.append({
            "Product ID"            : s.product_id,
            "Product Name"          : s.product_name,
            "SKU ID"                : s.sku_id,
            "SKU Name"              : s.seller_sku,
            "Retail price"          : retail,
            "Campaign Price Range"  : f">=100 and <{upper}",
            "Campaign price"        : s.suggested_price,
            "Campaign Price Reason" : "Campaign price must be lower than seller discount price",
        })

    analysis_rows = [{
        "SKU Name"          : s.seller_sku,
        "Product Name"      : s.product_name,
        "Stock"             : s.stock,
        "HPP"               : s.hpp,
        "L30D Min Price"    : s.l30d_min_price,
        "L30D Qty Sold"     : s.l30d_qty,
        "Suggested Price"   : s.suggested_price,
        "Est. Uang Masuk (Settlement)" : s.est_settlement,
        "Margin Net % (after fee+voucher)" : s.margin_pct,
        "Margin Gross % (HPP only)": s.gross_margin_pct,
        "Asumsi Fee %"      : s.fee_pct,
        "Asumsi Voucher %"  : s.voucher_pct,
        "Max Net Margin %"  : s.max_net_margin_pct,
        "Verdict"           : s.verdict,
        "Reason"            : s.reason,
    } for s in suggestions]

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        if import_rows:
            df_import = pd.DataFrame(import_rows)
            df_import.to_excel(writer, sheet_name="Campaign Import", index=False)
        else:
            pd.DataFrame([{"Note": "Tidak ada SKU eligible: cek filter stok/HPP/L30D"}]).to_excel(
                writer, sheet_name="Campaign Import", index=False)

        df_analysis = pd.DataFrame(analysis_rows)
        df_analysis.to_excel(writer, sheet_name="Analysis", index=False)

        meta = pd.DataFrame([
            {"Field": "Campaign Name", "Value": campaign_name},
            {"Field": "Generated At",  "Value": datetime.now().strftime("%Y-%m-%d %H:%M:%S WIB")},
            {"Field": "Total SKU dianalisis", "Value": len(suggestions)},
            {"Field": "Total SKU eligible (ready import)", "Value": len(import_rows)},
            {"Field": "Strong Join", "Value": sum(1 for s in suggestions if s.verdict == "Strong Join")},
            {"Field": "Join",        "Value": sum(1 for s in suggestions if s.verdict == "Join")},
            {"Field": "Borderline",  "Value": sum(1 for s in suggestions if s.verdict == "Borderline")},
            {"Field": "Jangan Ikut", "Value": sum(1 for s in suggestions if s.verdict == "Jangan Ikut")},
            {"Field": "Skip",        "Value": sum(1 for s in suggestions if s.verdict == "Skip")},
            {"Field": "Not Eligible","Value": sum(1 for s in suggestions if s.verdict == "Not Eligible")},
        ])
        meta.to_excel(writer, sheet_name="Meta", index=False)

    output.seek(0)
    return output


async def generate_campaign_excel(
    db                : AsyncSession,
    campaign_name     : str,
    strategy          : CampaignStrategy = "balanced",
    min_margin_pct    : float = 10.0,
    min_stock         : int   = 5,
    platform_fee_pct  : float = DEFAULT_PLATFORM_FEE_PCT,
    affiliate_fee_pct : float = DEFAULT_AFFILIATE_FEE_PCT,
    voucher_pct       : float = DEFAULT_VOUCHER_PCT,
    l30d_percentile   : float = 0.75,
    only_eligible     : bool  = True,
    require_l30d      : bool  = True,
) -> tuple[BytesIO, dict]:
    pool = await fetch_sku_pool(db, l30d_percentile=l30d_percentile)
    suggestions = [
        compute_suggestion(
            row, strategy, min_margin_pct, min_stock,
            platform_fee_pct=platform_fee_pct, affiliate_fee_pct=affiliate_fee_pct,
            voucher_pct=voucher_pct, require_l30d=require_l30d,
        )
        for row in pool
    ]
    suggestions = rank_suggestions(suggestions)
    excel_bytes = build_excel(suggestions, campaign_name, only_eligible=only_eligible)

    summary = {
        "total_analyzed"  : len(suggestions),
        "strong_join"     : sum(1 for s in suggestions if s.verdict == "Strong Join"),
        "join"            : sum(1 for s in suggestions if s.verdict == "Join"),
        "borderline"      : sum(1 for s in suggestions if s.verdict == "Borderline"),
        "jangan_ikut"     : sum(1 for s in suggestions if s.verdict == "Jangan Ikut"),
        "skip"            : sum(1 for s in suggestions if s.verdict == "Skip"),
        "not_eligible"    : sum(1 for s in suggestions if s.verdict == "Not Eligible"),
        "ready_to_import" : sum(1 for s in suggestions
                                 if s.verdict in ("Strong Join", "Join", "Borderline") and s.suggested_price),
        "fee_assumption"  : {
            "platform_fee_pct" : round(platform_fee_pct, 1),
            "affiliate_fee_pct": round(affiliate_fee_pct, 1),
            "voucher_pct"      : round(voucher_pct, 1),
            "total_fee_pct"    : round(platform_fee_pct + affiliate_fee_pct, 1),
            "total_cut_pct"    : round(platform_fee_pct + affiliate_fee_pct + voucher_pct, 1),
        },
        "preview"         : [
            {
                "seller_sku"      : s.seller_sku,
                "product_name"    : s.product_name,
                "product_id"      : s.product_id,
                "sku_id"          : s.sku_id,
                "stock"           : s.stock,
                "hpp"             : s.hpp,
                "l30d_min_price"  : s.l30d_min_price,
                "l30d_qty"        : s.l30d_qty,
                "suggested_price" : s.suggested_price,
                "est_settlement"  : s.est_settlement,
                "margin_pct"      : s.margin_pct,
                "gross_margin_pct": s.gross_margin_pct,
                "fee_pct"         : s.fee_pct,
                "voucher_pct"     : s.voucher_pct,
                "max_net_margin_pct": s.max_net_margin_pct,
                # Harga terendah yang tidak rugi setelah fee + voucher (margin 0).
                "impas_price"     : (math.ceil(s.hpp / (1 - (s.fee_pct + s.voucher_pct) / 100))
                                     if s.hpp and (s.fee_pct + s.voucher_pct) < 100 else None),
                "verdict"         : s.verdict,
                "reason"          : s.reason,
            }
            for s in suggestions[:500]
        ],
    }
    return excel_bytes, summary
