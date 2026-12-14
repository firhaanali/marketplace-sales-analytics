-- Kembalikan HANYA baris yang diubah migrasi 054 (dicatat di tabel cadangan).
UPDATE clean_sales c
SET settlement_status = b.settlement_status_lama
FROM backfill_054_settlement_batal b
WHERE c.order_item_key = b.order_item_key
  AND c.settlement_status = 'dibatalkan';
DROP TABLE IF EXISTS backfill_054_settlement_batal;
