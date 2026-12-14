-- Backfill: order batal yang tersimpan settlement_status='belum_turun'.
-- Penyebab: upsert hanya menimpa settlement_status saat data baru 'lunas', jadi order
-- yang dibatalkan SETELAH tersimpan tetap 'belum_turun' (diperbaiki lewat
-- services/settlement_status.py). Temuan audit mingguan 2026-10-30: 490 baris
-- (475 TikTok, 15 Shopee), semuanya settlement 0 dan fee 0.
--
-- Hanya menyentuh baris yang TIDAK membawa uang (settlement dan fee kosong/0) —
-- baris yang punya uang tidak pernah diubah. Idempoten: setelah berjalan, tak ada
-- baris yang cocok. Nilai lama dicatat dulu supaya bisa dikembalikan (.down.sql).
CREATE TABLE IF NOT EXISTS backfill_054_settlement_batal (
  order_item_key        TEXT PRIMARY KEY,
  settlement_status_lama TEXT,
  dicatat_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO backfill_054_settlement_batal (order_item_key, settlement_status_lama)
SELECT order_item_key, settlement_status
FROM clean_sales
WHERE order_status ILIKE '%batal%'
  AND settlement_status = 'belum_turun'
  AND COALESCE(settlement_amount, 0) = 0
  AND COALESCE(total_fees, 0) = 0
ON CONFLICT (order_item_key) DO NOTHING;

UPDATE clean_sales
SET settlement_status = 'dibatalkan'
WHERE order_status ILIKE '%batal%'
  AND settlement_status = 'belum_turun'
  AND COALESCE(settlement_amount, 0) = 0
  AND COALESCE(total_fees, 0) = 0;
