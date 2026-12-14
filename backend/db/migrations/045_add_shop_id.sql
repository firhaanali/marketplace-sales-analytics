-- Dimensi TOKO (shop_id) pada data transaksi & snapshot.
--
-- Token sudah bisa banyak toko per marketplace (uq_oauth_marketplace_shop),
-- tetapi data hasil sync hanya ditandai `marketplace`. Begitu toko TikTok
-- kedua disambungkan, penjualannya akan tercampur dengan toko pertama tanpa
-- bisa dipisah lagi — dan GMV ads toko kedua MENIMPA toko pertama karena
-- uq_ads_cost_bulan hanya (bulan, marketplace, tipe).
--
-- Kolom dibuat nullable (clean_sales, return_losses, snapshot): upload manual
-- tidak membawa identitas toko. ads_cost memakai '' (bukan NULL) karena ikut
-- unique key — NULL dianggap berbeda oleh Postgres sehingga upload ulang
-- akan menggandakan baris, bukan menimpanya.
--
-- Backfill: data lama diisi dengan toko yang SATU-SATUNYA terhubung untuk
-- marketplace tsb. Kalau sudah lebih dari satu toko, baris lama dibiarkan
-- NULL — tidak ada cara jujur untuk menebak toko asalnya.

BEGIN;

ALTER TABLE clean_sales           ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100);
ALTER TABLE return_losses         ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100);
ALTER TABLE tiktok_stock_snapshot ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100);
ALTER TABLE shopee_stock_snapshot ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100);
ALTER TABLE lazada_stock_snapshot ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100);
ALTER TABLE ads_cost              ADD COLUMN IF NOT EXISTS shop_id VARCHAR(100) NOT NULL DEFAULT '';

-- Toko tunggal per marketplace (hanya marketplace yang tepat punya 1 toko).
CREATE TEMP TABLE _toko_tunggal ON COMMIT DROP AS
SELECT marketplace, MIN(shop_id) AS shop_id
  FROM oauth_tokens
 WHERE marketplace IN ('tiktok', 'shopee', 'lazada')
 GROUP BY marketplace
HAVING COUNT(DISTINCT shop_id) = 1;

UPDATE clean_sales c SET shop_id = t.shop_id
  FROM _toko_tunggal t
 WHERE c.marketplace = t.marketplace AND c.shop_id IS NULL;

UPDATE return_losses r SET shop_id = t.shop_id
  FROM _toko_tunggal t
 WHERE r.marketplace = t.marketplace AND r.shop_id IS NULL;

UPDATE ads_cost a SET shop_id = t.shop_id
  FROM _toko_tunggal t
 WHERE a.marketplace = t.marketplace AND a.shop_id = '';

UPDATE tiktok_stock_snapshot s SET shop_id = t.shop_id
  FROM _toko_tunggal t WHERE t.marketplace = 'tiktok' AND s.shop_id IS NULL;
UPDATE shopee_stock_snapshot s SET shop_id = t.shop_id
  FROM _toko_tunggal t WHERE t.marketplace = 'shopee' AND s.shop_id IS NULL;
UPDATE lazada_stock_snapshot s SET shop_id = t.shop_id
  FROM _toko_tunggal t WHERE t.marketplace = 'lazada' AND s.shop_id IS NULL;

ALTER TABLE ads_cost DROP CONSTRAINT IF EXISTS uq_ads_cost_bulan;
ALTER TABLE ads_cost ADD CONSTRAINT uq_ads_cost_bulan
    UNIQUE (bulan, marketplace, tipe, shop_id);

CREATE INDEX IF NOT EXISTS ix_clean_sales_shop ON clean_sales (marketplace, shop_id);

COMMIT;
