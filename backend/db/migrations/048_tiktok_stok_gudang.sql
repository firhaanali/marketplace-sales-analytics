-- Rincian stok TikTok per gudang: [{"warehouse_id": "...", "quantity": 12}].
--
-- update_inventory TikTok WAJIB menyebut warehouse_id per SKU. Sync inventory
-- selama ini menjumlah quantity semua gudang lalu membuang ID-nya, sehingga
-- dorongan stok (nanti, setelah BigSeller dimatikan) tidak punya alamat
-- tujuan. Terisi pada refresh inventory berikutnya; NULL = belum pernah.
--
-- Rollback: ALTER TABLE tiktok_stock_snapshot DROP COLUMN IF EXISTS gudang;

ALTER TABLE tiktok_stock_snapshot ADD COLUMN IF NOT EXISTS gudang JSONB;
