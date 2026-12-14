-- Tambah kolom buyer_user_id untuk menjembatani fake-order detection
-- antara data manual (buyer_username = masked username) dengan data API
-- (yang hanya memberi user_id numerik terenkripsi).
--
-- Alur:
--   1. API sync mengisi buyer_user_id = user_id TikTok (numerik 19 digit).
--   2. Upload manual TIDAK menimpa buyer_user_id (COALESCE di upsert).
--   3. Setelah pattern-match menandai baris fake, sistem otomatis
--      mempropagasi flag ke semua baris yang punya buyer_user_id sama.

ALTER TABLE clean_sales ADD COLUMN IF NOT EXISTS buyer_user_id VARCHAR;
CREATE INDEX IF NOT EXISTS ix_clean_sales_buyer_user_id
  ON clean_sales(buyer_user_id) WHERE buyer_user_id IS NOT NULL;

-- Backfill data API sync lama: buyer_username numerik ('7494...') = user_id.
UPDATE clean_sales
   SET buyer_user_id = buyer_username
 WHERE buyer_user_id IS NULL
   AND buyer_username ~ '^[0-9]+$';
