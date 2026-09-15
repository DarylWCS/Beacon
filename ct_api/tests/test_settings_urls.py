"""Settings: plain-Postgres URL building vs the Cloud SQL Connector default."""

from app.config import Settings


def _plain(**over):
    base = dict(pg_host="postgres", db_user="csnx", db_password="qdi>v,zg_u%B7bIt", _env_file=None)
    base.update(over)
    return Settings(**base)


def test_default_is_connector_path():
    s = Settings(_env_file=None, pg_host=None)
    assert s.uses_plain_postgres is False


def test_plain_urls_target_both_databases():
    s = _plain()
    assert s.uses_plain_postgres is True
    assert s.database_url.endswith("@postgres:5432/ct_config")
    assert s.ct_data_url.endswith("@postgres:5432/ct_data")
    assert s.database_url.startswith("postgresql+asyncpg://csnx:")


def test_password_is_percent_encoded():
    s = _plain()
    assert "qdi%3Ev%2Czg_u%25B7bIt@" in s.database_url
    assert ">" not in s.database_url and "," not in s.database_url


def test_port_and_ssl_are_configurable():
    s = _plain(pg_port=6543, pg_sslmode="require")
    assert "@postgres:6543/" in s.database_url
    assert s.asyncpg_connect_args == {"ssl": "require"}
    assert _plain().asyncpg_connect_args == {"ssl": "disable"}
