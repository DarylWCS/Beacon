import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.config import settings as _settings
from app import crypto as _crypto


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("DB2_DSN", "DATABASE=CSNXCQA;HOSTNAME=1.2.3.4;PORT=50000;PROTOCOL=TCPIP;UID=db2inst1;PWD=secret")
    monkeypatch.setenv("CLICKHOUSE_HOST", "clickhouse")
    monkeypatch.setenv("CLICKHOUSE_PORT", "8123")
    monkeypatch.setenv("CLICKHOUSE_USER", "ct")
    monkeypatch.setenv("CLICKHOUSE_PASSWORD", "ct_local_pw")
    monkeypatch.setenv("CLICKHOUSE_DATABASE", "ct_events")
    monkeypatch.setenv("CLICKHOUSE_SECURE", "false")
    monkeypatch.setenv("CLOUD_SQL_INSTANCE", "proj:reg:inst")
    monkeypatch.setenv("DB_USER", "csnx")
    monkeypatch.setenv("DB_PASSWORD", "pgpw")
    monkeypatch.setenv("DB_DATA_NAME", "ct_data")
    monkeypatch.delenv("SNOWFLAKE_ACCOUNT", raising=False)

    # `app.config.settings` is a module-level singleton built once from the
    # real process env -- setting CT_SECRET_KEY via monkeypatch above does
    # NOT change `settings.secret_key` after the fact, so mutate the
    # singleton's attribute in place instead (monkeypatch auto-restores it).
    #
    # `app.crypto._fernet()` is `@lru_cache`'d, so it must be reset too or it
    # keeps returning a Fernet built from a stale key. We deliberately do
    # NOT follow the `importlib.reload(app.config)` / `del sys.modules[...]`
    # patterns used elsewhere in this test suite (e.g. test_crypto.py,
    # test_connections_api.py): those leave `sys.modules['app.config']` /
    # `['app.crypto']` absent afterwards (a `from pkg import submodule`
    # resolves the already-cached `pkg.submodule` attribute instead of
    # re-importing when the attribute is still present, so the `del
    # sys.modules[...]` never actually forces a fresh module and never gets
    # re-added either). That leaves `importlib.reload(...)` broken for every
    # test that runs later in the same session -- which is exactly what made
    # this fixture flaky when the full suite ran alphabetically after
    # test_crypto.py. Clearing the lru_cache directly is robust regardless of
    # what other test modules did to sys.modules.
    monkeypatch.setattr(_settings, "secret_key", Fernet.generate_key().decode())
    _crypto._fernet.cache_clear()


def test_parse_db2_dsn():
    from app.seed_connections import parse_db2_dsn
    p = parse_db2_dsn("DATABASE=D;HOSTNAME=h;PORT=50000;PROTOCOL=TCPIP;UID=u;PWD=pw")
    assert p == {"database": "D", "host": "h", "port": "50000", "user": "u", "password": "pw"}


async def test_seed_creates_defaults_and_repoints(db_session):
    from app.seed_connections import seed_connections
    from app.models.connection import Connection
    from app.models.batch_feed import BatchFeed

    feed = BatchFeed(name="f", source_type="db2", source_config={}, target_type="clickhouse",
                     target_schema="s", target_table="t", load_mode="full_refresh",
                     schedule_cron="0 * * * *", primary_key_columns=[])
    db_session.add(feed)
    await db_session.commit()

    await seed_connections(db_session)

    names = {c.name for c in (await db_session.execute(select(Connection))).scalars()}
    assert {"db2-default", "postgres-default", "clickhouse-default"} <= names
    assert "snowflake-default" not in names  # SNOWFLAKE_ACCOUNT unset

    await db_session.refresh(feed)
    assert feed.source_connection_id is not None
    assert feed.target_connection_id is not None


async def test_seed_is_idempotent(db_session):
    from app.seed_connections import seed_connections
    from app.models.connection import Connection
    from sqlalchemy import func
    await seed_connections(db_session)
    n1 = (await db_session.execute(select(func.count(Connection.id)))).scalar()
    await seed_connections(db_session)
    n2 = (await db_session.execute(select(func.count(Connection.id)))).scalar()
    assert n1 == n2
