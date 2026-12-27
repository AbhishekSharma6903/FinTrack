import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from models import Base

# asyncpg driver for async PostgreSQL
DATABASE_URL = os.getenv("DATABASE_URL", "").replace(
    "postgresql://", "postgresql+asyncpg://"
)

engine = create_async_engine(DATABASE_URL, echo=False)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False
)


async def init_db():
    """
    No-op since the Alembic `migrator` compose service now owns schema creation.
    We keep this function so main.py's lifespan code stays unchanged — if a
    future refactor removes the call, nothing breaks. See /migrations/ at the
    repo root for the actual schema-management flow.
    """
    return


async def get_db():
    """FastAPI dependency — yields a DB session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()