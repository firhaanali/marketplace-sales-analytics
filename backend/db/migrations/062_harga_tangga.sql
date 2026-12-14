-- Tangga harga Lazada ("harga umpan", services/harga_tangga.py): status per produk.
CREATE TABLE IF NOT EXISTS harga_tangga (
    produk         VARCHAR(100) PRIMARY KEY,
    rung           INTEGER      NOT NULL DEFAULT 0,
    harga_umpan    NUMERIC(14, 2) NOT NULL,
    harga_sekarang NUMERIC(14, 2) NOT NULL,
    sejak          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    diubah_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);
