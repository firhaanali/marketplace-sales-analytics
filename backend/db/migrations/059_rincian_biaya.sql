-- Rincian biaya per item pesanan dari data dana marketplace:
-- {"pendapatan": n, "biaya": {"<kode>": nilai_negatif, ...}}, sudah dibagi per item (bobot net_sales).
-- Rollback: ALTER TABLE clean_sales DROP COLUMN IF EXISTS rincian_biaya;
ALTER TABLE clean_sales ADD COLUMN IF NOT EXISTS rincian_biaya JSONB;
