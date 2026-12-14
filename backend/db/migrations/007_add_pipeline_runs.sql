CREATE TABLE IF NOT EXISTS pipeline_runs (
    id SERIAL PRIMARY KEY,

    job_id VARCHAR(64),
    run_type VARCHAR(32) NOT NULL DEFAULT 'upload',
    source VARCHAR(32) NOT NULL DEFAULT 'manual_upload',
    marketplace VARCHAR(64) NOT NULL DEFAULT 'tiktok',
    periode VARCHAR(16),

    status VARCHAR(32) NOT NULL DEFAULT 'queued',

    pesanan_filepath TEXT,
    income_filepath TEXT,
    pesanan_filename TEXT,
    income_filename TEXT,

    total_transaksi INTEGER DEFAULT 0,
    profit_terhitung INTEGER DEFAULT 0,
    pending_settlement INTEGER DEFAULT 0,
    jumlah_fake_order INTEGER DEFAULT 0,
    jumlah_fake_item INTEGER DEFAULT 0,
    total_gmv_ads NUMERIC(14, 2) DEFAULT 0,
    total_return_loss NUMERIC(14, 2) DEFAULT 0,

    summary_json JSONB,
    errors_json JSONB,

    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS pipeline_run_steps (
    id SERIAL PRIMARY KEY,

    run_id INTEGER NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,

    nama VARCHAR(255) NOT NULL,
    status VARCHAR(32) NOT NULL,
    detail TEXT,
    progress INTEGER,
    meta_json JSONB,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_job_id
ON pipeline_runs(job_id);

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_periode
ON pipeline_runs(periode);

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_status
ON pipeline_runs(status);

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_marketplace
ON pipeline_runs(marketplace);

CREATE INDEX IF NOT EXISTS ix_pipeline_runs_created_at
ON pipeline_runs(created_at DESC);

CREATE INDEX IF NOT EXISTS ix_pipeline_run_steps_run_id
ON pipeline_run_steps(run_id);