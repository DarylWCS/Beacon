"""Cloud SQL connection using the Python Connector + pg8000.

Mirrors ct_accumulator/db.py exactly. The worker uses pg8000 (sync) since the
event loop is sequential."""

import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)

_connector: Connector | None = None


def get_connection(config):
    """Get a pg8000 connection to Cloud SQL."""
    global _connector
    if _connector is None:
        _connector = Connector()

    conn = _connector.connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_name,
    )
    return conn


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
