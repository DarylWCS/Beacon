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
    db_name: str = "ct_data"


def test_disable_has_no_ssl_context():
    kw = plain_connect_kwargs(_Cfg(), "ct_data")
    assert kw == {"host": "postgres", "port": 5432, "user": "csnx", "password": "pw", "database": "ct_data"}


def test_require_adds_ssl_context():
    assert "ssl_context" in plain_connect_kwargs(_Cfg(pg_sslmode="require"), "ct_data")
