-- 033: Status listing produk (aktif/nonaktif) dari marketplace.
-- TikTok: ACTIVATE/DEACTIVATED/DRAFT/FREEZE/... (aktif = ACTIVATE)
-- Shopee: NORMAL/UNLIST/BANNED/... (aktif = NORMAL)
-- Dipakai utk filter "Produk Aktif / Nonaktif" di halaman Harga Jual.

ALTER TABLE tiktok_stock_snapshot
    ADD COLUMN IF NOT EXISTS status TEXT;

ALTER TABLE shopee_stock_snapshot
    ADD COLUMN IF NOT EXISTS status TEXT;
