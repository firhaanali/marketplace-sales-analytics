-- Migration: 004_add_fake_orders.sql
-- Jalankan: psql -d sales_etl -f 004_add_fake_orders.sql

-- ── Tabel daftar akun fake ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS fake_accounts (
    id              SERIAL PRIMARY KEY,
    pola_username   VARCHAR NOT NULL,   -- pola ter-mask dari TikTok, misal "n***ayluns"
                                        -- atau username penuh untuk Shopee
    keterangan      VARCHAR,            -- "Istri Admin", "Karyawan Andi", dll
    marketplace     VARCHAR NOT NULL DEFAULT 'tiktok',  -- tiktok | shopee | all
    aktif           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),

    CONSTRAINT uq_fake_account UNIQUE (pola_username, marketplace)
);

-- ── Tambah kolom ke clean_sales ────────────────────────────────────────
ALTER TABLE clean_sales
    ADD COLUMN IF NOT EXISTS buyer_username  VARCHAR,
    ADD COLUMN IF NOT EXISTS is_fake_order   BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS ix_clean_sales_fake ON clean_sales(is_fake_order);
CREATE INDEX IF NOT EXISTS ix_clean_sales_buyer ON clean_sales(buyer_username);

-- ── Grant permission ───────────────────────────────────────────────────
-- Ganti 'nama_user_app' dengan user PostgreSQL yang dipakai aplikasi
-- GRANT ALL PRIVILEGES ON TABLE fake_accounts TO nama_user_app;
-- GRANT ALL PRIVILEGES ON SEQUENCE fake_accounts_id_seq TO nama_user_app;