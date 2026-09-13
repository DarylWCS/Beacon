"""Postgres connection for ct_data. Mirrors ct_accumulator/db.py exactly.

Two paths, chosen by PG_HOST:
  * PG_HOST set   -> plain pg8000 connection (the Docker container now, Azure later)
  * PG_HOST unset -> Cloud SQL Python Connector (kept for rollback during the move)
The worker uses pg8000 (sync) since the event loop is sequential."""

import logging

logger = logging.getLogger(__name__)

_connector = None


def plain_connect_kwargs(config, database: str) -> dict:
    """pg8000.dbapi.connect(**kwargs) for a direct connection. Pure; unit-tested."""
    kwargs = {
        "host": config.pg_host,
        "port": config.pg_port,
        "user": config.db_user,
        "password": config.db_password,
        "database": database,
    }
    if config.pg_sslmode and config.pg_sslmode != "disable":
        import ssl
        kwargs["ssl_context"] = ssl.create_default_context()
    return kwargs


def get_connection(config):
    """Get a pg8000 connection to ct_data."""
    if config.pg_host:
        import pg8000.dbapi
        return pg8000.dbapi.connect(**plain_connect_kwargs(config, config.db_name))

    global _connector
    from google.cloud.sql.connector import Connector
    if _connector is None:
        _connector = Connector()
    return _connector.connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_name,
    )


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
