-- Penanda manual retur fraud (barang kembali bukan barang toko). Hanya catatan, tanpa efek ke marketplace.
CREATE TABLE IF NOT EXISTS retur_fraud_tanda (
    marketplace  VARCHAR(20)  NOT NULL,
    return_sn    VARCHAR(100) NOT NULL,
    order_id     VARCHAR(100),
    pembeli      VARCHAR(200),
    catatan      TEXT,
    ditandai_oleh VARCHAR(100),
    ditandai_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (marketplace, return_sn)
);
