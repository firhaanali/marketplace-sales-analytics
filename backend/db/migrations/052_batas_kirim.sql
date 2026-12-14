-- Batas waktu kirim pesanan (ship-by). Tanpa ini halaman Pesanan hanya bisa
-- mengurutkan dari yang terbaru, padahal yang menentukan prioritas kerja
-- adalah mana yang paling dekat jatuh tempo.
ALTER TABLE clean_sales ADD COLUMN IF NOT EXISTS shipping_due_time TIMESTAMPTZ;
ALTER TABLE clean_sales ADD COLUMN IF NOT EXISTS cancel_sla_time   TIMESTAMPTZ;

-- Dipakai untuk menyaring "yang jatuh tempo paling dekat" pada pesanan yang
-- masih menunggu diproses.
CREATE INDEX IF NOT EXISTS ix_clean_sales_shipping_due
  ON clean_sales (shipping_due_time)
  WHERE shipping_due_time IS NOT NULL;
