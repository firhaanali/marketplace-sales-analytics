-- 036: Monitor kesehatan listing.
-- Alasan moderasi (audit_failed_reasons) ditangkap saat sync inventory yang
-- sudah fetch detail tiap produk — tidak ada panggilan API tambahan.
ALTER TABLE tiktok_stock_snapshot ADD COLUMN IF NOT EXISTS audit_reasons TEXT;

-- Anti-dobel notifikasi: satu baris per (produk, status). Status berubah
-- (mis. FAILED -> FREEZE) dianggap kejadian baru dan diberitahukan lagi.
CREATE TABLE IF NOT EXISTS listing_issue_log (
    id          SERIAL PRIMARY KEY,
    marketplace TEXT NOT NULL,
    product_id  TEXT NOT NULL,
    status      TEXT NOT NULL,
    reasons     TEXT,
    notified_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (marketplace, product_id, status)
);
