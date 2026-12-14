-- 027: Stock snapshot per SKU dari TikTok Product API
-- Pakai utk:
--   1. Stock-aware proposal (high stock + slow sales → promo besar,
--      low stock + fast sales → voucher last chance)
--   2. Parity check vs Shopee saat Shopee live (compare stock TikTok vs Shopee)

CREATE TABLE IF NOT EXISTS tiktok_stock_snapshot (
  tiktok_sku_id       TEXT PRIMARY KEY,
  tiktok_product_id   TEXT NOT NULL,
  seller_sku          TEXT,                  -- resolved dari clean_sales kalau ada
  product_name        TEXT,
  stock_qty           INTEGER NOT NULL,
  stock_committed     INTEGER,               -- reserved untuk pending order
  stock_available     INTEGER,               -- = stock_qty - stock_committed
  fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_stock_snapshot_seller_sku
  ON tiktok_stock_snapshot (seller_sku)
  WHERE seller_sku IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_stock_snapshot_product
  ON tiktok_stock_snapshot (tiktok_product_id);

CREATE INDEX IF NOT EXISTS ix_stock_snapshot_fetched
  ON tiktok_stock_snapshot (fetched_at DESC);
