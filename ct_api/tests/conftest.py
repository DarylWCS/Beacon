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
            or name in ("tenants", "tenant_companies", "user_tenants", "tenant_readers")
            or name == "api_clients"
            or name == "api_datasets"
            or name == "reports"
            or name in ("event_types", "event_fields", "metrics", "accumulators")
            or name in ("budget_activities", "budgets")
            or name in ("insight_runs", "parameters")
            or name == "odata_views"
            or name.startswith("schema_") or name.startswith("catalog_")
        ]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=wanted))
    SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with SessionLocal() as session:
        yield session
    await engine.dispose()


def _offline_ch(sql, params=None):
    raise ConnectionError("no ClickHouse in tests")


class _OfflineBuilder:
    def command(self, sql):
        raise ConnectionError("no ClickHouse in tests")

    def query(self, sql, params=None):
        raise ConnectionError("no ClickHouse in tests")

    def refresh_and_wait(self, mv):
        raise ConnectionError("no ClickHouse in tests")

    def insert(self, table, rows, columns):
        raise ConnectionError("no ClickHouse in tests")


@pytest_asyncio.fixture
async def client(db_session):
    from app.clickhouse import get_ch_query
    from app.metrics.ch_builder import get_builder

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    # Saving a measure or metric builds ClickHouse objects. Without these, a test that
    # does not care would try to reach a real server. A test that does care overrides
    # them again with its own fakes.
    app.dependency_overrides[get_ch_query] = lambda: _offline_ch
    app.dependency_overrides[get_builder] = lambda: _OfflineBuilder()
    from app.clickhouse import get_ch_admin

    def _offline_admin():
        raise ConnectionError("no ClickHouse in tests")
    app.dependency_overrides[get_ch_admin] = lambda: _offline_admin
    # Saving a feed or an event type builds its ClickHouse objects in the background
    # (schema manager Phase 3); tests that care replace this with a recorder.
    from app.schema.build import get_build_scheduler
    app.dependency_overrides[get_build_scheduler] = lambda: (lambda kind, ref: None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
