"""Plain-Postgres connection parameters (PG_HOST path)."""

import os
import sys
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db import plain_connect_kwargs  # noqa: E402


@dataclass
class _Cfg:
    pg_host: str = "postgres"
    pg_port: int = 5432
    pg_sslmode: str = "disable"
    db_user: str = "csnx"
    db_password: str = "pw"
    db_config_name: str = "ct_config"
    db_data_name: str = "ct_data"


def test_disable_has_no_ssl_context_and_targets_named_database():
    kw = plain_connect_kwargs(_Cfg(), "ct_config")
    assert kw == {"host": "postgres", "port": 5432, "user": "csnx", "password": "pw", "database": "ct_config"}


def test_require_adds_ssl_context():
    kw = plain_connect_kwargs(_Cfg(pg_sslmode="require"), "ct_data")
    assert kw["database"] == "ct_data"
    assert "ssl_context" in kw


def test_port_passthrough():
    assert plain_connect_kwargs(_Cfg(pg_port=6543), "ct_config")["port"] == 6543
