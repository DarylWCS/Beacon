import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.main import app
from app.db import get_db
from app.models import Base


@pytest_asyncio.fixture
async def db_session():
    # Shared in-memory SQLite: StaticPool keeps one connection so every
    # session sees the same database for the life of the test.
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # batch_feeds.primary_key_columns uses postgresql.ARRAY with a SQLite JSON
    # variant, so it (and the connections table its FKs reference) can now be
    # created here too.
    async with engine.begin() as conn:
        wanted = [
            t for name, t in Base.metadata.tables.items()
            if name.startswith("atlas_")
            or name.startswith("ai_")
            or name.startswith("batch_feed")
            or name == "connections"
            or name == "app_settings"
            or name == "api_clients"
            or name == "api_datasets"
            or name in ("event_types", "event_fields", "metrics", "accumulators")
        ]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=wanted))
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
