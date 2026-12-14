-- ============================================================
-- Migration 011: Auth (users) + Audit Trail (audit_logs)
-- ============================================================

-- ── Tabel users ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      VARCHAR(100) NOT NULL UNIQUE,
    email         VARCHAR(200),
    password_hash VARCHAR(200) NOT NULL,
    role          VARCHAR(50)  NOT NULL DEFAULT 'viewer'
                  CHECK (role IN ('superadmin', 'staff', 'viewer')),
    is_active     BOOLEAN      NOT NULL DEFAULT TRUE,
    last_login    TIMESTAMPTZ,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_users_username  ON users (username);
CREATE INDEX IF NOT EXISTS ix_users_role      ON users (role);
CREATE INDEX IF NOT EXISTS ix_users_is_active ON users (is_active);

-- ── Tabel audit_logs ─────────────────────────────────────────
-- Mencatat setiap operasi tulis: CREATE, UPDATE, DELETE, LOGIN, LOGOUT, TOGGLE
CREATE TABLE IF NOT EXISTS audit_logs (
    id                BIGSERIAL    PRIMARY KEY,
    user_id           INTEGER      REFERENCES users(id) ON DELETE SET NULL,
    username_snapshot VARCHAR(100),              -- disimpan agar tetap terbaca walau user dihapus
    action            VARCHAR(100) NOT NULL,     -- 'LOGIN', 'CREATE_HPP', 'DELETE_SKU', dsb.
    resource_type     VARCHAR(100),              -- 'hpp', 'sku', 'fake_account', 'user', 'expense', dsb.
    resource_id       VARCHAR(200),              -- ID / key resource yang diubah
    detail            JSONB,                     -- {"old": {...}, "new": {...}} atau konteks lain
    ip_address        VARCHAR(50),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_audit_logs_user_id       ON audit_logs (user_id);
CREATE INDEX IF NOT EXISTS ix_audit_logs_action        ON audit_logs (action);
CREATE INDEX IF NOT EXISTS ix_audit_logs_resource_type ON audit_logs (resource_type);
CREATE INDEX IF NOT EXISTS ix_audit_logs_created_at    ON audit_logs (created_at DESC);

-- ── Seed: akun superadmin default ────────────────────────────
-- Password awal versi publik: ganti-sandi-ini (bcrypt, rounds=12).
-- GANTI PASSWORD SETELAH PERTAMA LOGIN!
INSERT INTO users (username, email, password_hash, role, is_active)
VALUES (
    'superadmin',
    'admin@example.com',
    '$2b$12$vHnUc06QmLnUgvWvF/aQNugM7p/6k5Lc685rOgNgHrgi9.Nb8HZhO',
    'superadmin',
    TRUE
)
ON CONFLICT (username) DO NOTHING;

-- ── Auto-update updated_at trigger untuk users ───────────────
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_users_updated_at ON users;
CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
