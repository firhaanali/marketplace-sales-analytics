-- Kandidat kreator affiliate hasil pengumpul latar (services/kreator_kandidat.py).
-- Data publik marketplace kreator TikTok; disaring & diperingkat dari sini, bukan per panggilan API.
CREATE TABLE IF NOT EXISTS kreator_kandidat (
    username            VARCHAR(100) PRIMARY KEY,
    nickname            TEXT,
    avatar_url          TEXT,
    follower_count      BIGINT,
    creator_level       INTEGER,
    category_ids        JSONB,
    kategori            JSONB,
    gender              VARCHAR(20),
    gender_pct          NUMERIC(6, 2),            -- persen 0–100 (TikTok mengirim basis poin)
    usia                JSONB,
    avg_video_view      BIGINT,
    avg_live_uv         BIGINT,
    gmv                 NUMERIC(16, 2),
    gmv_video           NUMERIC(16, 2),
    gmv_live            NUMERIC(16, 2),
    mata_uang           VARCHAR(8),
    gmv_range           TEXT,
    pertama_dilihat     TIMESTAMPTZ NOT NULL DEFAULT now(),
    terakhir_dilihat    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Satu rekaman per kreator per minggu: dasar "penjualan konsisten" (TikTok hanya memberi angka saat ini).
CREATE TABLE IF NOT EXISTS kreator_snapshot (
    username        VARCHAR(100) NOT NULL,
    minggu          DATE NOT NULL,
    gmv             NUMERIC(16, 2),
    follower_count  BIGINT,
    avg_video_view  BIGINT,
    avg_live_uv     BIGINT,
    PRIMARY KEY (username, minggu)
);
