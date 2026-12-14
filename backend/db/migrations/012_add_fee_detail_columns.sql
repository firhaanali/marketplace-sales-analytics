-- Migration 012: Tambah kolom fee per-komponen di clean_sales
-- Memisahkan platform_commission (yg sekarang gabungan) ke 4 kolom terpisah:
--   fee_platform  = Platform commission fee
--   fee_dynamic   = Dynamic commission
--   fee_cashback  = Bonus cashback service fee
--   fee_opf       = Order processing fee (flat)
--
-- platform_commission tetap ada sebagai sum keempat kolom (backward compat).
-- Shopee orders: fee_platform=platform_commission, fee_dynamic/cashback/opf=0.
-- Kolom baru disimpan sebagai NEGATIF (konvensi sama dengan total_fees).
-- Data lama (sebelum migrasi) akan bernilai 0 — perlu re-upload income file.

ALTER TABLE clean_sales
  ADD COLUMN IF NOT EXISTS fee_platform  NUMERIC(14,2) DEFAULT 0,
  ADD COLUMN IF NOT EXISTS fee_dynamic   NUMERIC(14,2) DEFAULT 0,
  ADD COLUMN IF NOT EXISTS fee_cashback  NUMERIC(14,2) DEFAULT 0,
  ADD COLUMN IF NOT EXISTS fee_opf       NUMERIC(14,2) DEFAULT 0;
