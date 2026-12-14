-- Rencana stok per SKU dari halaman Sinkron Stok — BELUM dikirim ke marketplace.
--
-- Selama BigSeller masih mengelola stok, perubahan dari dashboard hanya
-- disimpan sebagai rencana untuk dibandingkan dan diperiksa. Kunci = SKU
-- kanonik (huruf kecil, setelah alias), sama dengan kunci di halaman.
--
-- stok_saat_dibuat: angka tiap kanal saat rencana disimpan, {"tiktok": 70,
-- "shopee": 0}. Rencana bisa menunggu berjam-jam; pesanan yang masuk di
-- antaranya membuat target lama terlalu tinggi. Pratinjau membandingkannya
-- dengan stok terkini dan memberi peringatan.
--
-- Rollback: DROP TABLE IF EXISTS stok_rencana;  (tidak ada tabel lain yang
-- bergantung padanya)

CREATE TABLE IF NOT EXISTS stok_rencana (
    seller_sku        TEXT PRIMARY KEY,
    stok_target       INTEGER NOT NULL CHECK (stok_target >= 0),
    stok_saat_dibuat  JSONB,
    diubah_oleh       TEXT,
    diubah_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
