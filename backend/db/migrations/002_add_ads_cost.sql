-- Migration: 002_add_ads_cost.sql
-- Jalankan: psql -d sales_etl -f 002_add_ads_cost.sql

CREATE TABLE IF NOT EXISTS ads_cost (
    id           SERIAL PRIMARY KEY,
    bulan        VARCHAR NOT NULL,           -- "2026-01"
    marketplace  VARCHAR NOT NULL,           -- "tiktok"
    tipe         VARCHAR NOT NULL,           -- "gmv_ads" | "other"
    jumlah       INTEGER NOT NULL,           -- jumlah transaksi potongan
    total_amount NUMERIC(14,2) NOT NULL,     -- total nilai (negatif = pengeluaran)
    raw_detail   JSONB,                      -- opsional: breakdown per transaksi
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    updated_at   TIMESTAMPTZ DEFAULT NOW(),

    CONSTRAINT uq_ads_cost_bulan UNIQUE (bulan, marketplace, tipe)
);

CREATE INDEX IF NOT EXISTS ix_ads_cost_bulan ON ads_cost(bulan);