-- 028: Shopee stock snapshot — parallel struktur dengan tiktok_stock_snapshot.
-- Dipakai utk parity check TikTok vs Shopee per seller_sku.

CREATE TABLE IF NOT EXISTS shopee_stock_snapshot (
  shopee_model_id     BIGINT PRIMARY KEY,         -- model_id Shopee (= variant ID)
  shopee_item_id      BIGINT NOT NULL,            -- item_id Shopee (= product ID)
  seller_sku          TEXT,                       -- model_sku atau item_sku Shopee
  product_name        TEXT,
  stock_qty           INTEGER NOT NULL,
  stock_reserved      INTEGER,                    -- stock yg sudah committed ke buyer
  stock_available     INTEGER,
  fetched_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_shopee_stock_seller_sku
  ON shopee_stock_snapshot (seller_sku)
  WHERE seller_sku IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_shopee_stock_item
  ON shopee_stock_snapshot (shopee_item_id);

CREATE INDEX IF NOT EXISTS ix_shopee_stock_fetched
  ON shopee_stock_snapshot (fetched_at DESC);
