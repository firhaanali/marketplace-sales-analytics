-- Log pengiriman stok ke marketplace (services/stok_kirim.py).
--
-- Satu baris per listing yang dikirim, berhasil maupun gagal. Tujuannya
-- menjawab "siapa menulis stok listing ini terakhir, kapan, dari berapa
-- menjadi berapa" — pertanyaan pertama setiap kali terjadi oversell. Tanpa
-- log ini, angka stok di marketplace bisa berasal dari BigSeller, Seller
-- Center, atau sistem ini tanpa jejak.
--
-- sumber: manual (tombol Kirim, superadmin) | otomatis (cermin setelah
-- sinkron pesanan). kanal = kunci kanal di halaman (tiktok | tiktok:<shop>).
--
-- Rollback: DROP TABLE IF EXISTS stok_kirim_log;  (tidak ada yang bergantung)

CREATE TABLE IF NOT EXISTS stok_kirim_log (
    id           BIGSERIAL PRIMARY KEY,
    dibuat_at    TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    sumber       TEXT NOT NULL,
    oleh         TEXT,
    seller_sku   TEXT NOT NULL,
    kanal        TEXT NOT NULL,
    marketplace  TEXT NOT NULL,
    shop_id      TEXT,
    produk_id    TEXT,
    varian_id    TEXT,
    dari         INTEGER,
    menjadi      INTEGER NOT NULL,
    status       TEXT NOT NULL,
    pesan        TEXT,
    CONSTRAINT ck_stok_kirim_status CHECK (status IN ('ok', 'gagal'))
);

CREATE INDEX IF NOT EXISTS ix_stok_kirim_log_at  ON stok_kirim_log (dibuat_at DESC);
CREATE INDEX IF NOT EXISTS ix_stok_kirim_log_sku ON stok_kirim_log (seller_sku, dibuat_at DESC);
