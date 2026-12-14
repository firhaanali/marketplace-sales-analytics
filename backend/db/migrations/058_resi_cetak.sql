-- Catatan cetak resi di server (dulu hanya di localStorage satu browser), lintas marketplace.
-- Rollback: DROP TABLE IF EXISTS resi_cetak;

CREATE TABLE IF NOT EXISTS resi_cetak (
    marketplace    TEXT        NOT NULL,
    package_id     TEXT        NOT NULL,
    order_id       TEXT,
    shop_id        TEXT,
    jumlah         INTEGER     NOT NULL DEFAULT 0,
    pertama_at     TIMESTAMPTZ,
    terakhir_at    TIMESTAMPTZ,
    terakhir_oleh  TEXT,
    PRIMARY KEY (marketplace, package_id)
);
CREATE INDEX IF NOT EXISTS ix_resi_cetak_order ON resi_cetak (order_id);
