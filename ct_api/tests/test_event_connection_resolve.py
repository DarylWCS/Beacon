import importlib
import sys

import pytest
from cryptography.fernet import Fernet


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    monkeypatch.setenv("CT_SECRET_KEY", Fernet.generate_key().decode())
    # This file sorts alphabetically right after tests/test_crypto.py, whose
    # fixture does `del sys.modules['app.config']` / `['app.crypto']` without
    # ever re-adding them (see test_for_event_store_resolved.py for the full
    # explanation). Guard with a real import before reload so this fixture
    # works regardless of run order / full-suite position.
    for mod in ("app.config", "app.crypto"):
        if mod not in sys.modules:
            importlib.import_module(mod)
    from app import config as c
    importlib.reload(c)
    from app import crypto
    importlib.reload(crypto)


@pytest.mark.asyncio
async def test_resolve_returns_none_when_unset(db_session):
    from app.event_connection import resolve_event_clickhouse_params
    assert await resolve_event_clickhouse_params(db_session) is None


@pytest.mark.asyncio
async def test_resolve_builds_params_from_connection(db_session):
    from app.crypto import encrypt_secrets
    from app.models.connection import Connection
    from app.models.app_setting import AppSetting, EVENT_CH_KEY
    from app.event_connection import resolve_event_clickhouse_params

    conn = Connection(
        name="ch-cloud", conn_type="clickhouse", enabled=True,
        params={"host": "cloud", "port": "8443", "user": "ct_ingest",
                "database": "ct_events", "secure": True},
        secrets_encrypted=encrypt_secrets({"password": "pw"}),
    )
    db_session.add(conn)
    await db_session.flush()
    db_session.add(AppSetting(key=EVENT_CH_KEY, value=conn.id))
    await db_session.commit()

    params = await resolve_event_clickhouse_params(db_session)
    assert params == {
        "host": "cloud", "port": 8443, "username": "ct_ingest",
        "password": "pw", "database": "ct_events", "secure": True,
    }
