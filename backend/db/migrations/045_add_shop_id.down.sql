-- ROLLBACK migrasi 045 — jalankan HANYA bila kode dikembalikan ke versi
-- sebelum multi-toko (revert PR / redeploy deploy lama di Railway).
--
-- Kenapa perlu, padahal kolom tambahan biasanya aman diabaikan kode lama:
-- uq_ads_cost_bulan kini (bulan, marketplace, tipe, shop_id). Kode lama
-- menyimpan GMV dengan shop_id default '' — tidak bentrok dengan baris yang
-- sudah ter-backfill ('<shop_id toko>'), sehingga sync bulan yang sama akan
-- MENAMBAH baris baru, bukan menimpa → biaya iklan terhitung dua kali.
--
-- Kalau sudah ada >1 toko per marketplace, baris GMV per toko DIGABUNG
-- (dijumlah) per (bulan, marketplace, tipe) — kembali ke perilaku lama.

BEGIN;

ALTER TABLE ads_cost DROP CONSTRAINT IF EXISTS uq_ads_cost_bulan;

WITH gabung AS (
    SELECT MIN(id) AS id_simpan, bulan, marketplace, tipe,
           SUM(jumlah) AS jumlah, SUM(total_amount) AS total_amount
      FROM ads_cost
     GROUP BY bulan, marketplace, tipe
)
UPDATE ads_cost a
   SET jumlah = g.jumlah, total_amount = g.total_amount
  FROM gabung g
 WHERE a.id = g.id_simpan;

DELETE FROM ads_cost a
 USING ads_cost b
 WHERE a.bulan = b.bulan AND a.marketplace = b.marketplace AND a.tipe = b.tipe
   AND a.id > b.id;

ALTER TABLE ads_cost ADD CONSTRAINT uq_ads_cost_bulan UNIQUE (bulan, marketplace, tipe);

DROP INDEX IF EXISTS ix_clean_sales_shop;

ALTER TABLE ads_cost              DROP COLUMN IF EXISTS shop_id;
ALTER TABLE clean_sales           DROP COLUMN IF EXISTS shop_id;
ALTER TABLE return_losses         DROP COLUMN IF EXISTS shop_id;
ALTER TABLE tiktok_stock_snapshot DROP COLUMN IF EXISTS shop_id;
ALTER TABLE shopee_stock_snapshot DROP COLUMN IF EXISTS shop_id;
ALTER TABLE lazada_stock_snapshot DROP COLUMN IF EXISTS shop_id;

COMMIT;
