from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from config.settings import settings


def url_asyncpg(url: str) -> str:
    """Accept the plain postgres:// URL that Neon/Supabase consoles hand out; asyncpg takes `ssl`, not `sslmode`."""
    u = make_url(url)
    query = dict(u.query)
    if "sslmode" in query:
        query.setdefault("ssl", query.pop("sslmode"))
    query.pop("channel_binding", None)
    if u.drivername in ("postgres", "postgresql"):
        u = u.set(drivername="postgresql+asyncpg")
    return u.set(query=query).render_as_string(hide_password=False)


# Supabase session pooler allows 15 connections per database; leave room for backups and the migration job.
engine = create_async_engine(
    url_asyncpg(settings.DATABASE_URL),
    echo=False,
    pool_pre_ping=True,
    pool_recycle=300,
    pool_size=5,
    max_overflow=5,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase):
    pass

async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
