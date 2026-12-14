-- Migration 008: OAuth token storage untuk integrasi marketplace API
-- Menyimpan access_token + refresh_token per marketplace + shop

CREATE TABLE IF NOT EXISTS oauth_tokens (
    id              SERIAL PRIMARY KEY,
    marketplace     VARCHAR(50)  NOT NULL,           -- 'tiktok', 'shopee', dst
    shop_id         VARCHAR(100) NOT NULL,            -- ID toko di marketplace
    shop_name       VARCHAR(200),                     -- nama toko (untuk display)
    access_token    TEXT         NOT NULL,
    refresh_token   TEXT,
    token_type      VARCHAR(50)  DEFAULT 'bearer',
    expires_at      TIMESTAMP WITH TIME ZONE,         -- kapan access_token expired
    refresh_expires_at TIMESTAMP WITH TIME ZONE,      -- kapan refresh_token expired
    scope           TEXT,                             -- permission scope yang diizinkan
    raw_response    JSONB,                            -- simpan response mentah untuk audit
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_oauth_marketplace_shop UNIQUE (marketplace, shop_id)
);

CREATE INDEX IF NOT EXISTS ix_oauth_tokens_marketplace ON oauth_tokens (marketplace);
CREATE INDEX IF NOT EXISTS ix_oauth_tokens_active     ON oauth_tokens (is_active);

-- Log setiap sync yang dilakukan via API
CREATE TABLE IF NOT EXISTS api_sync_log (
    id              SERIAL PRIMARY KEY,
    marketplace     VARCHAR(50)  NOT NULL,
    shop_id         VARCHAR(100) NOT NULL,
    sync_type       VARCHAR(50)  NOT NULL,   -- 'orders', 'settlements', 'full'
    status          VARCHAR(20)  NOT NULL,   -- 'running', 'success', 'error'
    started_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMP WITH TIME ZONE,
    records_fetched INTEGER      DEFAULT 0,
    records_saved   INTEGER      DEFAULT 0,
    error_message   TEXT,
    periode         VARCHAR(7),              -- 'YYYY-MM' jika sync per bulan
    meta            JSONB
);

CREATE INDEX IF NOT EXISTS ix_sync_log_marketplace ON api_sync_log (marketplace, shop_id);
CREATE INDEX IF NOT EXISTS ix_sync_log_status      ON api_sync_log (status);
