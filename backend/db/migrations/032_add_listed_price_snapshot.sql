-- 032: Tambah harga jual (listed price) yang DITERAPKAN seller di marketplace
-- ke stock snapshot. Berbeda dari net_sales (harga setelah diskon/settle) —
-- ini harga listing aktif yang dilihat pembeli. Diisi saat inventory sync.

ALTER TABLE tiktok_stock_snapshot
    ADD COLUMN IF NOT EXISTS price          NUMERIC,   -- harga jual aktif (sale price)
    ADD COLUMN IF NOT EXISTS original_price NUMERIC;   -- harga coret / sebelum diskon

ALTER TABLE shopee_stock_snapshot
    ADD COLUMN IF NOT EXISTS price          NUMERIC,
    ADD COLUMN IF NOT EXISTS original_price NUMERIC;
