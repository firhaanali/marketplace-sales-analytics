-- Migration 015: tambah kolom diskon range (min–max) di tabel promotions
-- Memungkinkan promo menyimpan diskon tetap (diskon_pct saja)
-- atau range (diskon_pct = min, diskon_pct_max = max).
-- Berlaku juga untuk diskon nominal Rp.

ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS diskon_pct_max     NUMERIC(5, 2),
    ADD COLUMN IF NOT EXISTS diskon_nominal_max NUMERIC(14, 2);

COMMENT ON COLUMN promotions.diskon_pct IS
    'Persen diskon tetap ATAU batas bawah range (jika diskon_pct_max diisi)';
COMMENT ON COLUMN promotions.diskon_pct_max IS
    'Batas atas range diskon persen. NULL = diskon tetap (bukan range)';
COMMENT ON COLUMN promotions.diskon_nominal IS
    'Nominal diskon Rp tetap ATAU batas bawah range (jika diskon_nominal_max diisi)';
COMMENT ON COLUMN promotions.diskon_nominal_max IS
    'Batas atas range diskon nominal Rp. NULL = nominal tetap (bukan range)';
