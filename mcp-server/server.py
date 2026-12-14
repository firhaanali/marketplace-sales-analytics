"""
Marketplace Sales Analytics MCP Server: read-only backend tools as MCP primitives.

Setup:
  pip install -r requirements.txt
  credentials in mcp-server/.env (gitignored): MSA_USER, MSA_PASS, optional MSA_BASE_URL

Read-only by design (13 Dec 2026): the account this server uses (claude-llm) has 'Baca' on every
feature group in Manajemen Akun → Hak Akses, so every POST is refused (403). Writing to the stores
goes through the web app, where preview, confirmation and audit happen in front of the owner.
Endpoints restricted to superadmin (audit log, TikTok affiliate) are left out for the same reason.
"""

from __future__ import annotations

from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from client import ApiClient


mcp = FastMCP("sales-analytics")

# Lazy client init so a missing .env does not crash startup
_client: Optional[ApiClient] = None


def get_client() -> ApiClient:
    global _client
    if _client is None:
        _client = ApiClient()
    return _client


def _params(**kv: Any) -> dict:
    return {k: v for k, v in kv.items() if v is not None}


# ── Insight ─────────────────────────────────────────────────────────────────

@mcp.tool()
async def action_items() -> dict:
    """
    Things that need the owner's attention now (Perlu Tindakan): stockouts, stock out of balance
    across channels, SKUs without HPP, expiring promos, sync errors, expiring tokens, return spikes.
    """
    return await get_client().get("/report/action-items")


@mcp.tool()
async def action_proposals() -> dict:
    """Proposed actions with target SKUs and suggested parameters (price, promo, slow stock)."""
    return await get_client().get("/report/action-proposals")


@mcp.tool()
async def opportunities() -> dict:
    """Sales opportunities (Peluang Penjualan): below break-even, uncompetitive price, stock to clear, campaigns."""
    return await get_client().get("/report/opportunities")


# ── Profit & finance ────────────────────────────────────────────────────────

@mcp.tool()
async def profit_summary(bulan: Optional[str] = None, marketplace: Optional[str] = None) -> dict:
    """
    Profit KPIs for a month: omzet, laba bersih, HPP, fees, ads, returns, COD bounce, laba bisnis.

    Args:
        bulan: YYYY-MM (WIB). Default: this month.
        marketplace: 'tiktok', 'shopee' or 'lazada'. Default: all.
    """
    return await get_client().get("/report/profit/summary", params=_params(bulan=bulan, marketplace=marketplace))


@mcp.tool()
async def profit_per_sku(bulan: Optional[str] = None, marketplace: Optional[str] = None) -> Any:
    """
    Profit per SKU for a month: qty, net sales, fees, HPP, laba kotor/bersih, margin.

    Args:
        bulan: YYYY-MM (WIB). Default: this month.
        marketplace: 'tiktok', 'shopee' or 'lazada'. Default: all.
    """
    return await get_client().get("/report/profit", params=_params(bulan=bulan, marketplace=marketplace))


@mcp.tool()
async def profit_comparison(bulan: Optional[str] = None, marketplace: Optional[str] = None) -> dict:
    """Month-over-month KPI deltas. Args: bulan YYYY-MM, marketplace tiktok|shopee|lazada."""
    return await get_client().get("/report/profit/comparison", params=_params(bulan=bulan, marketplace=marketplace))


@mcp.tool()
async def profit_forecast() -> dict:
    """This month's net sales and profit forecast from the last 6 months, with confidence and trend."""
    return await get_client().get("/report/profit-forecast")


@mcp.tool()
async def financial_report(bulan: Optional[str] = None, marketplace: Optional[str] = None) -> dict:
    """Financial report (Laporan Keuangan) for a month. Args: bulan YYYY-MM, marketplace tiktok|shopee|lazada."""
    return await get_client().get("/report/financial", params=_params(bulan=bulan, marketplace=marketplace))


@mcp.tool()
async def anomalies(bulan: Optional[str] = None) -> dict:
    """Abnormal transactions: price outliers, buyer bursts, negative sales. Args: bulan YYYY-MM (default last 30 days)."""
    return await get_client().get("/report/anomalies", params=_params(bulan=bulan))


# ── Orders ──────────────────────────────────────────────────────────────────

@mcp.tool()
async def orders(
    marketplace: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    dari: Optional[str] = None,
    sampai: Optional[str] = None,
    page: int = 1,
) -> dict:
    """
    Orders across marketplaces (Pesanan), newest first, with per-order profit (settled or estimated).
    Recipient names are removed from the result.

    Args:
        marketplace: 'tiktok', 'shopee' or 'lazada'.
        status: belum_bayar | diproses | dikirim | selesai | dibatalkan | retur.
        q: order id, tracking number or SKU.
        dari, sampai: YYYY-MM-DD (WIB).
        page: page number.
    """
    hasil = await get_client().get("/report/pesanan", params=_params(
        marketplace=marketplace, status=status, q=q, dari=dari, sampai=sampai, page=page))
    for o in hasil.get("items") or []:
        o.pop("penerima", None)
    return hasil


# ── Stock ───────────────────────────────────────────────────────────────────

@mcp.tool()
async def stock_products(
    q: Optional[str] = None,
    filter_status: Optional[str] = None,
    group_by: Optional[str] = "product",
    limit: int = 50,
) -> dict:
    """
    Effective stock per product/SKU across TikTok, Shopee, Lazada and the warehouse, with sales speed,
    days of cover and advice (restock, overstock, clear).

    Args:
        q: product name or SKU.
        filter_status: all | stockout | timpang | low | healthy | mismatched.
        group_by: 'product' (variants nested) or 'sku'.
        limit: max 500.
    """
    return await get_client().get("/report/inventory-status", params=_params(
        q=q, filter_status=filter_status, group_by=group_by, limit=min(500, limit)))


@mcp.tool()
async def warehouse_stock(q: Optional[str] = None, saring: str = "semua", page: int = 1) -> dict:
    """
    Warehouse stock (Stok Gudang) per product: physical, ordered, available vs each channel, with the
    last stock count and what was sold since.

    Args:
        q: product name or SKU.
        saring: semua | belum_dihitung | beda_kanal | beda_tiktok | minus.
        page: page number (50 products per page).
    """
    return await get_client().get("/report/stok-gudang/produk", params=_params(q=q, saring=saring, page=page))


@mcp.tool()
async def restock() -> Any:
    """Restock recommendations from effective stock and 60-day sales speed."""
    return await get_client().get("/report/restock")


# ── Master data & system ────────────────────────────────────────────────────

@mcp.tool()
async def hpp(q: Optional[str] = None, limit: int = 50) -> dict:
    """HPP (cost of goods) history per SKU, newest first per SKU. Args: q SKU or product name, limit max 500."""
    return await get_client().get("/master/hpp", params=_params(q=q, limit=min(500, limit)))


@mcp.tool()
async def sync_status() -> dict:
    """Last sync per shop and how stale the data is. Check before drawing conclusions from recent data."""
    return await get_client().get("/report/sync-overview")


if __name__ == "__main__":
    mcp.run()
