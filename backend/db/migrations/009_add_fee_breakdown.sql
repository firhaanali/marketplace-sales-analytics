-- Migration 009: Tambah kolom breakdown fee ke clean_sales
-- platform_commission = biaya komisi marketplace (TikTok commission fee, Shopee admin fee, dll.)
-- affiliate_commission = biaya komisi affiliator/kreator (TikTok Affiliate Commission, Shopee AMS)

ALTER TABLE clean_sales
    ADD COLUMN IF NOT EXISTS platform_commission NUMERIC(14, 2) DEFAULT 0,
    ADD COLUMN IF NOT EXISTS affiliate_commission NUMERIC(14, 2) DEFAULT 0;

-- Data lama: isi dengan 0 (tidak bisa dipecah retroaktif karena hanya total_fees yg disimpan)
UPDATE clean_sales SET platform_commission = 0 WHERE platform_commission IS NULL;
UPDATE clean_sales SET affiliate_commission = 0 WHERE affiliate_commission IS NULL;
