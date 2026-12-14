-- Migration 025: tambah kolom utk menyimpan list produk yg ikut promo TikTok
-- dari endpoint GET /promotion/202309/activities/{id}.
--
-- Format synced_products (JSONB array):
-- [
--   {
--     "tiktok_product_id": "1000000000000000014",
--     "activity_price": { "amount": "360000", "currency": "IDR" },
--     "quantity_limit": -1,
--     "quantity_per_user": -1
--   },
--   ...
-- ]
--
-- Mapping ke seller_sku lokal saat ini BELUM, perlu lookup ke TikTok
-- Product API atau ke clean_sales (yang punya seller_sku per order).

ALTER TABLE promotions
  ADD COLUMN IF NOT EXISTS synced_products JSONB,
  ADD COLUMN IF NOT EXISTS synced_products_at TIMESTAMPTZ;

COMMENT ON COLUMN promotions.synced_products IS
  'List produk yg ikut promo, di-fetch dari TikTok activity detail. '
  'Setiap item: {tiktok_product_id, activity_price, quantity_limit, quantity_per_user}';

COMMENT ON COLUMN promotions.synced_products_at IS
  'Timestamp terakhir kali synced_products di-update dari TikTok API';
