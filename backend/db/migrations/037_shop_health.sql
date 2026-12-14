-- 037: Snapshot kesehatan toko.
-- Diambil berkala supaya dashboard tidak memanggil API tiap kali dibuka
-- (lambat + kena rate limit), dan supaya penurunan skor bisa terlihat
-- sebagai tren, bukan cuma angka hari ini.
CREATE TABLE IF NOT EXISTS shop_health (
    id          SERIAL PRIMARY KEY,
    marketplace TEXT NOT NULL,
    shop_id     TEXT NOT NULL,
    rating      NUMERIC,           -- skor keseluruhan (Shopee: 1-5)
    gagal_total INTEGER,           -- jumlah metrik yang melanggar target
    metrik      JSONB,             -- rincian per metrik
    fetched_at  TIMESTAMPTZ DEFAULT now(),
    UNIQUE (marketplace, shop_id, fetched_at)
);

CREATE INDEX IF NOT EXISTS ix_shop_health_terbaru
    ON shop_health (marketplace, fetched_at DESC);
