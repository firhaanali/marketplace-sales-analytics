-- Migration 026: simpan TikTok internal product_id + sku_id di clean_sales.
--
-- Kenapa: synced_products dari promo TikTok pakai internal ID (19-digit),
-- bukan seller_sku readable. Untuk mapping promo→produk-yang-ikut, butuh
-- tabel jembatan tiktok_id ↔ seller_sku. Sumber paling lengkap adalah
-- clean_sales (tiap order line item punya keduanya):
-- - Manual CSV upload: ada kolom "SKU ID" (TikTok internal SKU)
-- - API sync: order detail return sku.sku_id, sku.product_id
--
-- Setelah ALTER + re-sync / re-upload, query mapping jadi mudah:
--   SELECT DISTINCT tiktok_sku_id, seller_sku, product_name
--     FROM clean_sales
--    WHERE tiktok_sku_id IS NOT NULL
--   ORDER BY product_name;

ALTER TABLE clean_sales
  ADD COLUMN IF NOT EXISTS tiktok_sku_id      TEXT,
  ADD COLUMN IF NOT EXISTS tiktok_product_id  TEXT;

CREATE INDEX IF NOT EXISTS ix_clean_sales_tiktok_sku_id
  ON clean_sales (tiktok_sku_id) WHERE tiktok_sku_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_clean_sales_tiktok_product_id
  ON clean_sales (tiktok_product_id) WHERE tiktok_product_id IS NOT NULL;

COMMENT ON COLUMN clean_sales.tiktok_sku_id IS
  'Internal TikTok SKU ID (variant-level, 19-digit). Sumber: CSV kolom "SKU ID" atau API sku.sku_id';

COMMENT ON COLUMN clean_sales.tiktok_product_id IS
  'Internal TikTok product ID (parent, 19-digit). Sumber: API sku.product_id; manual CSV biasanya tidak punya';
