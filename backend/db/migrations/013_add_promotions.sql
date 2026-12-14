-- 013_add_promotions.sql
-- Tabel untuk mencatat diskon produk, flash sale, campaign, voucher toko

CREATE TABLE IF NOT EXISTS promotions (
    id                  SERIAL PRIMARY KEY,
    nama                VARCHAR(255) NOT NULL,
    tipe                VARCHAR(50)  NOT NULL,   -- 'diskon' | 'flash_sale' | 'campaign' | 'voucher'
    marketplace         VARCHAR(50),             -- 'tiktok' | 'shopee' | NULL = semua marketplace
    diskon_pct          NUMERIC(5,2),            -- persentase diskon (opsional, misal 20.00 = 20%)
    diskon_nominal      NUMERIC(14,2),           -- nominal diskon dalam rupiah (opsional)
    mulai_at            TIMESTAMP WITH TIME ZONE NOT NULL,
    berakhir_at         TIMESTAMP WITH TIME ZONE NOT NULL,
    notif_hari_sebelum  INTEGER NOT NULL DEFAULT 3,  -- notifikasi H-N sebelum berakhir
    catatan             TEXT,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at          TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_promotions_berakhir_at ON promotions(berakhir_at);
CREATE INDEX IF NOT EXISTS idx_promotions_is_active   ON promotions(is_active);
CREATE INDEX IF NOT EXISTS idx_promotions_tipe        ON promotions(tipe);
