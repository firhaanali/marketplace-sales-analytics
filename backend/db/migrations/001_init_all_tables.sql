-- Migration: 001_init_all_tables.sql
-- Jalankan: psql -d sales_etl -f 001_init_all_tables.sql

CREATE TABLE IF NOT EXISTS master_sku (
    seller_sku   VARCHAR PRIMARY KEY,
    nama_produk  VARCHAR NOT NULL,
    variasi      VARCHAR,
    kategori     VARCHAR,
    status_aktif BOOLEAN DEFAULT TRUE,
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    updated_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS master_hpp_history (
    id           SERIAL PRIMARY KEY,
    seller_sku   VARCHAR NOT NULL REFERENCES master_sku(seller_sku),
    hpp          NUMERIC(14,2) NOT NULL,
    berlaku_dari DATE NOT NULL,
    catatan      TEXT,
    dibuat_oleh  VARCHAR,
    created_at   TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_hpp_sku_tanggal UNIQUE (seller_sku, berlaku_dari)
);

CREATE TABLE IF NOT EXISTS raw_upload (
    id           SERIAL PRIMARY KEY,
    tipe         VARCHAR NOT NULL,      -- pesanan | income
    marketplace  VARCHAR NOT NULL,      -- tiktok | tokopedia | shopee
    filename     VARCHAR NOT NULL,
    filepath     VARCHAR NOT NULL,
    periode      VARCHAR,               -- "2026-01"
    jumlah_baris INTEGER,
    uploaded_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS clean_sales (
    order_item_key    VARCHAR PRIMARY KEY,   -- order_id__seller_sku
    order_id          VARCHAR NOT NULL,
    seller_sku        VARCHAR NOT NULL,
    variation         VARCHAR,
    product_name      VARCHAR,
    quantity          INTEGER DEFAULT 1,
    marketplace       VARCHAR NOT NULL,

    net_sales         NUMERIC(14,2),
    handling_fee      NUMERIC(14,2) DEFAULT 0,

    order_status      VARCHAR,
    settlement_status VARCHAR DEFAULT 'belum_turun',

    total_fees        NUMERIC(14,2),
    platform_discounts NUMERIC(14,2),
    settlement_amount NUMERIC(14,2),

    paid_time         TIMESTAMPTZ,
    settled_time      TIMESTAMPTZ,
    bulan             VARCHAR,

    raw_upload_id     INTEGER REFERENCES raw_upload(id),
    created_at        TIMESTAMPTZ DEFAULT NOW(),
    updated_at        TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_clean_sales_bulan       ON clean_sales(bulan);
CREATE INDEX IF NOT EXISTS ix_clean_sales_seller_sku  ON clean_sales(seller_sku);
CREATE INDEX IF NOT EXISTS ix_clean_sales_order_id    ON clean_sales(order_id);
CREATE INDEX IF NOT EXISTS ix_clean_sales_settlement  ON clean_sales(settlement_status);

CREATE TABLE IF NOT EXISTS sales_profit_fact (
    id            SERIAL PRIMARY KEY,
    bulan         VARCHAR NOT NULL,
    seller_sku    VARCHAR NOT NULL,
    marketplace   VARCHAR NOT NULL,
    nama_produk   VARCHAR,

    qty           INTEGER DEFAULT 0,
    net_sales     NUMERIC(14,2) DEFAULT 0,
    total_fees    NUMERIC(14,2) DEFAULT 0,
    platform_disc NUMERIC(14,2) DEFAULT 0,
    handling_fee  NUMERIC(14,2) DEFAULT 0,
    hpp_per_unit  NUMERIC(14,2),
    hpp_total     NUMERIC(14,2) DEFAULT 0,

    laba_kotor    NUMERIC(14,2) DEFAULT 0,
    laba_bersih   NUMERIC(14,2) DEFAULT 0,
    margin_pct    NUMERIC(6,2),

    jumlah_order  INTEGER DEFAULT 0,
    jumlah_pending INTEGER DEFAULT 0,

    calculated_at TIMESTAMPTZ DEFAULT NOW(),

    CONSTRAINT uq_profit_bulan_sku UNIQUE (bulan, seller_sku, marketplace)
);
