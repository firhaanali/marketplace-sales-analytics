-- Index untuk penyegaran stok "yang baru terjual" (services/stok_terjual.py).
-- Tiap sinkron pesanan (20 menit) kita menanyakan baris clean_sales yang MASUK
-- sejak putaran sebelumnya; tanpa index itu seq scan seluruh tabel tiap kali.
CREATE INDEX IF NOT EXISTS ix_clean_sales_created_at
  ON clean_sales (created_at);
