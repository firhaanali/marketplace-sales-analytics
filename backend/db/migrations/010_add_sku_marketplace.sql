-- Migration 010: Tambah kolom marketplace ke master_sku
-- Tujuan: membedakan SKU TikTok vs Shopee yang berbeda untuk produk yang sama
-- NULL = berlaku untuk semua marketplace

ALTER TABLE master_sku
    ADD COLUMN IF NOT EXISTS marketplace VARCHAR DEFAULT NULL;

-- Update existing rows: leave NULL (means 'semua')
-- No data migration needed — existing SKUs apply to all marketplaces
