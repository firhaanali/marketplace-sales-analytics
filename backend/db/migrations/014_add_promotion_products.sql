-- 014_add_promotion_products.sql
-- Tambah tabel produk per campaign + kolom komisi_pct di promotions

-- Kolom komisi default per campaign (default 10%)
ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS komisi_pct NUMERIC(5,2) NOT NULL DEFAULT 10.00;

-- Tabel produk yang diikutsertakan dalam suatu promo/campaign
CREATE TABLE IF NOT EXISTS promotion_products (
    id              SERIAL PRIMARY KEY,
    promotion_id    INTEGER NOT NULL REFERENCES promotions(id) ON DELETE CASCADE,
    seller_sku      VARCHAR(255) NOT NULL,
    nama_produk     VARCHAR(255),           -- snapshot dari master_sku, boleh null kalau SKU baru
    harga_normal    NUMERIC(14,2) NOT NULL, -- harga jual normal sebelum promo
    harga_promo     NUMERIC(14,2) NOT NULL, -- harga yang diajukan untuk campaign
    komisi_pct      NUMERIC(5,2),           -- override komisi per produk; NULL = ikut campaign
    hpp             NUMERIC(14,2),          -- snapshot HPP saat ditambahkan
    created_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE (promotion_id, seller_sku)
);

CREATE INDEX IF NOT EXISTS idx_promo_products_promotion_id ON promotion_products(promotion_id);
CREATE INDEX IF NOT EXISTS idx_promo_products_sku         ON promotion_products(seller_sku);
