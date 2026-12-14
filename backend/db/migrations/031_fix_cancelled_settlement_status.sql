-- 031_fix_cancelled_settlement_status.sql
--
-- Root cause: settlement_status di-set 'lunas'/'belum_turun' hanya berdasar
-- ada/tidaknya settled_time, mengabaikan order_status. Order batal yang muncul
-- di settlement statement (settlement_amount = 0, barang balik) ke-flag 'lunas'
-- → ikut terhitung di agregat profit/margin (distorsi laba ke bawah). Order batal
-- lain ke-flag 'belum_turun' → muncul keliru di laporan pending settlement.
--
-- Fix kode: joiner.py + tiktok_sync.py + shopee_sync.py kini set 'dibatalkan'
-- untuk order batal. Migration ini backfill data historis yang sudah terlanjur.

UPDATE clean_sales
SET settlement_status = 'dibatalkan'
WHERE settlement_status <> 'dibatalkan'
  AND (order_status ILIKE '%batal%' OR order_status ILIKE '%cancel%');
