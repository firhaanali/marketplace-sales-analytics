-- Migration: 003_add_return_losses.sql
-- Jalankan: psql -d sales_etl -f 003_add_return_losses.sql

CREATE TABLE IF NOT EXISTS return_losses (
    id              SERIAL PRIMARY KEY,
    bulan           VARCHAR NOT NULL,
    marketplace     VARCHAR NOT NULL,
    order_id        VARCHAR NOT NULL,
    seller_sku      VARCHAR,
    tipe_retur      VARCHAR NOT NULL,   -- 'full_return' | 'partial_return'

    -- Nilai dari income file
    refund_subtotal  NUMERIC(14,2) DEFAULT 0,  -- nilai barang yang diretur (negatif)
    fees_tetap       NUMERIC(14,2) DEFAULT 0,  -- komisi yang tetap dipotong (negatif)
    settlement_retur NUMERIC(14,2) DEFAULT 0,  -- net settlement (biasanya negatif)

    -- Kerugian yang dihitung
    kerugian_komisi  NUMERIC(14,2) DEFAULT 0,  -- abs(fees_tetap) — komisi hangus
    kerugian_total   NUMERIC(14,2) DEFAULT 0,  -- total kerugian bisnis dari retur ini

    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),

    CONSTRAINT uq_return_order UNIQUE (order_id, marketplace)
);

CREATE INDEX IF NOT EXISTS ix_return_losses_bulan ON return_losses(bulan);
CREATE INDEX IF NOT EXISTS ix_return_losses_seller_sku ON return_losses(seller_sku);