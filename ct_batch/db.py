"""Postgres connections for ct_config (run history) and ct_data (target tables).

Two paths, chosen by PG_HOST:
  * PG_HOST set   -> plain pg8000 connection (the Docker container now, Azure later)
  * PG_HOST unset -> Cloud SQL Python Connector (kept for rollback during the move)
Both return a pg8000 DB-API connection, so callers do not change.
"""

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


def _plain_connect(config, database: str):
    import pg8000.dbapi
    return pg8000.dbapi.connect(**plain_connect_kwargs(config, database))


def _connector_connect(config, database: str):
    global _connector
    from google.cloud.sql.connector import Connector
    if _connector is None:
        _connector = Connector()
    return _connector.connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=database,
    )


def _connect(config, database: str):
    if config.pg_host:
        return _plain_connect(config, database)
    return _connector_connect(config, database)


def get_config_connection(config):
    """Connection to ct_config — used to write batch_feed_runs and update watermarks."""
    return _connect(config, config.db_config_name)


def get_data_connection(config):
    """Connection to ct_data — used to write the actual feed target tables."""
    return _connect(config, config.db_data_name)


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
