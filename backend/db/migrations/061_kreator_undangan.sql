-- Undangan kolaborasi ke kreator (services/kreator_undangan.py).
-- creator_open_id = ID buram TikTok yang diminta endpoint undangan; tidak pernah dikirim ke frontend.
ALTER TABLE kreator_kandidat ADD COLUMN IF NOT EXISTS creator_open_id TEXT;

-- Satu baris per kreator yang pernah diundang: mencegah undangan ganda.
CREATE TABLE IF NOT EXISTS kreator_undangan (
    username          VARCHAR(100) PRIMARY KEY,
    diundang_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    komisi_pct        NUMERIC(5, 2),
    produk            JSONB,
    collaboration_id  TEXT,
    status            VARCHAR(30) NOT NULL DEFAULT 'terkirim',
    catatan           TEXT
);
