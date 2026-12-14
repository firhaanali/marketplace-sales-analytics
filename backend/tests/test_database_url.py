from config.database import url_asyncpg


def test_url_konsol_supabase_jadi_asyncpg():
    u = url_asyncpg("postgresql://postgres.abc:p%40ss@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require")
    assert u.startswith("postgresql+asyncpg://postgres.abc:p%40ss@")
    assert u.endswith("/postgres?ssl=require")


def test_url_neon_buang_channel_binding():
    u = url_asyncpg("postgres://u:p@ep-x.ap-southeast-1.aws.neon.tech/db?sslmode=require&channel_binding=require")
    assert u == "postgresql+asyncpg://u:p@ep-x.ap-southeast-1.aws.neon.tech/db?ssl=require"


def test_url_asyncpg_tidak_berubah():
    u = "postgresql+asyncpg://u:p@host/db?ssl=require"
    assert url_asyncpg(u) == u
