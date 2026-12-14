-- Tambah kolom untuk sync promo dari API marketplace.
-- external_id = ID asli di marketplace (activity_id/promotion_id/coupon_id).
-- source      = 'manual' (default) atau 'tiktok' / 'shopee' bila hasil sync API.
-- Pair (marketplace, external_id) harus unik supaya re-sync idempotent.

ALTER TABLE promotions
    ADD COLUMN IF NOT EXISTS external_id VARCHAR(100),
    ADD COLUMN IF NOT EXISTS source      VARCHAR(32) NOT NULL DEFAULT 'manual';

CREATE UNIQUE INDEX IF NOT EXISTS uq_promotions_marketplace_external_id
    ON promotions (marketplace, external_id)
    WHERE external_id IS NOT NULL;
