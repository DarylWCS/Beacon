"""Cloud SQL connections for ct_config (run history) and ct_data (target tables)."""

import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)

_connector: Connector | None = None


def _get_connector() -> Connector:
    global _connector
    if _connector is None:
        _connector = Connector()
    return _connector


def get_config_connection(config):
    """Connection to ct_config — used to write batch_feed_runs and update watermarks."""
    return _get_connector().connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_config_name,
    )


def get_data_connection(config):
    """Connection to ct_data — used to write the actual feed target tables."""
    return _get_connector().connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_data_name,
    )


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
