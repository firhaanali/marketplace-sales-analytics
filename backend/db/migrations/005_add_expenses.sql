-- Migration: 005_add_expenses.sql
-- Jalankan: psql -d sales_etl -f 005_add_expenses.sql

-- ── Template pengeluaran rutin (gaji, dll) ────────────────────────────
CREATE TABLE IF NOT EXISTS recurring_expenses (
    id              SERIAL PRIMARY KEY,
    nama            VARCHAR NOT NULL,           -- "Gaji Andi", "Gaji Siti"
    kategori        VARCHAR NOT NULL DEFAULT 'operasional',
                                                -- 'gaji' | 'operasional' | 'lainnya'
    nominal         NUMERIC(14, 2) NOT NULL,    -- Rp per bulan
    tanggal_potong  INTEGER,                    -- tanggal tiap bulan (1-31), NULL = manual
    catatan         TEXT,
    aktif           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ── Log pengeluaran aktual per bulan ─────────────────────────────────
CREATE TABLE IF NOT EXISTS expense_logs (
    id                   SERIAL PRIMARY KEY,
    bulan                VARCHAR NOT NULL,       -- "2026-01"
    nama                 VARCHAR NOT NULL,       -- "Plastik bungkus", "Gaji Andi"
    kategori             VARCHAR NOT NULL DEFAULT 'operasional',
    nominal              NUMERIC(14, 2) NOT NULL,
    tanggal              DATE,                  -- tanggal aktual pengeluaran
    catatan              TEXT,
    sumber               VARCHAR NOT NULL DEFAULT 'manual',
                                                -- 'manual' | 'recurring'
    recurring_expense_id INTEGER REFERENCES recurring_expenses(id) ON DELETE SET NULL,
    created_at           TIMESTAMPTZ DEFAULT NOW(),
    updated_at           TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_expense_logs_bulan ON expense_logs(bulan);
CREATE INDEX IF NOT EXISTS ix_expense_logs_kategori ON expense_logs(kategori);

-- Grant (ganti nama_user_app dengan user PostgreSQL Anda)
-- GRANT ALL PRIVILEGES ON TABLE recurring_expenses TO nama_user_app;
-- GRANT ALL PRIVILEGES ON TABLE expense_logs TO nama_user_app;
-- GRANT ALL PRIVILEGES ON SEQUENCE recurring_expenses_id_seq TO nama_user_app;
-- GRANT ALL PRIVILEGES ON SEQUENCE expense_logs_id_seq TO nama_user_app;