-- Mode bayangan: tiap putaran mencatat berapa SKU yang stok kanalnya beda dari hitungan gudang (tanpa menulis ke marketplace).
CREATE TABLE IF NOT EXISTS stok_bayangan_run (
    id          BIGSERIAL PRIMARY KEY,
    dibuat_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    sku_dinilai INTEGER NOT NULL,
    sku_beda    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS stok_bayangan_beda (
    run_id      BIGINT NOT NULL REFERENCES stok_bayangan_run(id) ON DELETE CASCADE,
    seller_sku  TEXT NOT NULL,
    kanal       TEXT NOT NULL,
    gudang      INTEGER NOT NULL,
    kanal_stok  INTEGER NOT NULL,
    PRIMARY KEY (run_id, seller_sku, kanal)
);
CREATE INDEX IF NOT EXISTS ix_stok_bayangan_run_at ON stok_bayangan_run (dibuat_at);
