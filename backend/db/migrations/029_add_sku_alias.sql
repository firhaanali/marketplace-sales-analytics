-- 029: SKU alias mapping antar marketplace.
-- Use case: single-merchant jualan produk sama di TikTok + Shopee tapi pakai
-- seller_sku string berbeda. Tanpa alias, HPP lookup gagal di marketplace
-- yg SKU-nya tidak persis cocok dgn master_sku.
--
-- Contoh row:
--   alias_sku=Ixora-Beige-AS, canonical_sku=Ixora-Beige-All Size,
--   marketplace=shopee, source=manual
--
-- Saat sync, HPP lookup pakai alias resolution dulu:
--   shopee_sku → check sku_alias → canonical_sku → master_hpp_history

CREATE TABLE IF NOT EXISTS sku_alias (
  id              SERIAL PRIMARY KEY,
  alias_sku       TEXT NOT NULL,
  canonical_sku   TEXT NOT NULL,                  -- harus exist di master_sku
  marketplace     TEXT NOT NULL,                  -- 'shopee' | 'tiktok'
  source          TEXT NOT NULL DEFAULT 'manual', -- 'manual' | 'auto_suggest'
  confidence      NUMERIC(5,2),                   -- 0-100, untuk auto-suggest
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_by      TEXT,
  UNIQUE (alias_sku, marketplace)
);

CREATE INDEX IF NOT EXISTS ix_sku_alias_lookup
  ON sku_alias (alias_sku, marketplace);

CREATE INDEX IF NOT EXISTS ix_sku_alias_canonical
  ON sku_alias (canonical_sku);
