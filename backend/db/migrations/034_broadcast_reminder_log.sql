-- 034: Log reminder Broadcast (3x/minggu) — anti-dobel per hari + rotasi skema.
CREATE TABLE IF NOT EXISTS broadcast_reminder_log (
    id          SERIAL PRIMARY KEY,
    sent_date   DATE NOT NULL UNIQUE,
    scheme_key  TEXT,
    created_at  TIMESTAMPTZ DEFAULT now()
);
