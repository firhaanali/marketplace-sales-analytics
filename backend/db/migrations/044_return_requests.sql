-- Permintaan retur dari marketplace, LENGKAP dengan alasan dan foto bukti.
--
-- `return_losses` hanya menyimpan uang (refund, fee, kerugian). Alasan retur
-- dan foto yang diunggah pembeli tidak pernah tersimpan di mana pun, padahal
-- justru itu satu-satunya pembeda antara retur jujur dan penyalahgunaan —
-- sehingga setiap pemeriksaan harus dilakukan satu per satu di Seller Center.
--
-- Tabel ini terpisah dari `return_losses` karena beda sumber dan beda umur:
-- return_losses dihitung dari statement settlement, sedangkan baris di sini
-- berasal dari API retur dan berubah statusnya selama sengketa berjalan.

CREATE TABLE IF NOT EXISTS return_requests (
    id                  SERIAL PRIMARY KEY,
    marketplace         VARCHAR(20)  NOT NULL,
    return_sn           VARCHAR(64)  NOT NULL,
    order_id            VARCHAR(64)  NOT NULL,

    status              VARCHAR(40),
    reason              VARCHAR(80),          -- kode, mis. WRONG_ITEM
    text_reason         TEXT,                 -- tulisan pembeli
    refund_amount       NUMERIC(14,2),
    buyer_username      VARCHAR(120),

    images              JSONB,                -- foto bukti dari PEMBELI
    buyer_videos        JSONB,
    product_images      JSONB,                -- foto produk ASLI, utk pembanding
    product_name        TEXT,

    seller_proof_status VARCHAR(40),
    seller_due_date     TIMESTAMPTZ,          -- tenggat unggah bukti sanggahan
    needs_logistics     BOOLEAN,

    create_time         TIMESTAMPTZ,
    update_time         TIMESTAMPTZ,
    raw                 JSONB,

    created_at          TIMESTAMPTZ DEFAULT now(),
    updated_at          TIMESTAMPTZ DEFAULT now(),

    CONSTRAINT uq_return_request UNIQUE (marketplace, return_sn)
);

CREATE INDEX IF NOT EXISTS ix_return_requests_order ON return_requests (order_id);
CREATE INDEX IF NOT EXISTS ix_return_requests_due   ON return_requests (seller_due_date);
