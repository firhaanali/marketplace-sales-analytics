-- 035: Snapshot stok+harga+status produk Lazada (mirror shopee_stock_snapshot).
CREATE TABLE IF NOT EXISTS lazada_stock_snapshot (
    lazada_sku_id    TEXT PRIMARY KEY,
    lazada_item_id   TEXT NOT NULL,
    seller_sku       TEXT,
    product_name     TEXT,
    stock_qty        INTEGER NOT NULL DEFAULT 0,
    stock_available  INTEGER,
    price            NUMERIC,
    original_price   NUMERIC,
    status           TEXT,
    fetched_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_lazada_snapshot_seller_sku
    ON lazada_stock_snapshot (seller_sku) WHERE seller_sku IS NOT NULL;
