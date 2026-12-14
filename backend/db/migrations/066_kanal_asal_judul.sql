-- Asal pesanan TikTok Shop (commerce_platform: TIKTOK_SHOP / TOKOPEDIA) dan riwayat judul produk.
ALTER TABLE clean_sales ADD COLUMN IF NOT EXISTS kanal_asal TEXT;

CREATE TABLE IF NOT EXISTS judul_produk_riwayat (
    id            BIGSERIAL PRIMARY KEY,
    marketplace   TEXT NOT NULL,
    product_id    TEXT NOT NULL,
    judul_lama    TEXT,
    judul_baru    TEXT NOT NULL,
    terdeteksi_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_judul_produk_riwayat_waktu ON judul_produk_riwayat (terdeteksi_at);
