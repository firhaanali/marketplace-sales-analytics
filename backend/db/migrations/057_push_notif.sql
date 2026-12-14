-- Notifikasi Web Push: langganan per perangkat + penanda "sudah diberi tahu sampai kapan".
-- Rollback: DROP TABLE IF EXISTS push_langganan; DROP TABLE IF EXISTS push_state;

CREATE TABLE IF NOT EXISTS push_langganan (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER     NOT NULL,
    endpoint    TEXT        NOT NULL UNIQUE,
    p256dh      TEXT        NOT NULL,
    auth        TEXT        NOT NULL,
    user_agent  TEXT,
    dibuat_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    terakhir_ok TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_push_langganan_user ON push_langganan (user_id);

CREATE TABLE IF NOT EXISTS push_state (
    kunci     TEXT PRIMARY KEY,
    nilai     TEXT        NOT NULL,
    diubah_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
