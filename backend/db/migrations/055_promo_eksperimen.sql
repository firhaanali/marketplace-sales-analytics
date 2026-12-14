-- Buku hasil promo (services/hasil_promo.py).
--
-- Satu baris = satu aksi promo yang kita buat di marketplace (add-on, flash,
-- voucher, bundle...) beserta SKU yang dipengaruhinya. Hasilnya TIDAK disimpan:
-- dihitung dari clean_sales saat dibaca (unit/omzet selama promo vs periode
-- sama panjang sebelum mulai), jadi selalu ikut data terbaru.
--
-- Rollback: DROP TABLE IF EXISTS promo_eksperimen;  (tidak ada yang bergantung)

CREATE TABLE IF NOT EXISTS promo_eksperimen (
    id            BIGSERIAL PRIMARY KEY,
    dibuat_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    dibuat_oleh   TEXT,
    jenis         TEXT NOT NULL,
    marketplace   TEXT NOT NULL,
    shop_id       TEXT,
    external_id   TEXT,
    nama          TEXT NOT NULL,
    mulai_at      TIMESTAMPTZ NOT NULL,
    berakhir_at   TIMESTAMPTZ NOT NULL,
    skus          JSONB NOT NULL,
    tujuan        TEXT,
    catatan       TEXT,
    CONSTRAINT ck_promo_eksperimen_waktu CHECK (berakhir_at > mulai_at)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_promo_eksperimen_ext
    ON promo_eksperimen (marketplace, jenis, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_promo_eksperimen_mulai ON promo_eksperimen (mulai_at);
