"""Executes lookup queries against the CSNX DB2 database via JDBC/ODBC."""

import logging
from mapping_loader import EventLookup

logger = logging.getLogger(__name__)


class DbLookupExecutor:
    """Executes lookup queries using a DB-API 2.0 connection.

    Works with any DB-API 2.0 driver (ibm_db_dbi for DB2, psycopg2 for Postgres, etc.).
    The connection is passed in so the caller controls lifecycle and pooling.
    """

    def __init__(self, get_connection):
        """
        Args:
            get_connection: A callable that returns a DB-API 2.0 connection.
                            Called on each lookup to support connection pooling.
        """
        self._get_connection = get_connection

    def execute_lookup(self, lookup: EventLookup, row: dict) -> dict | None:
        """Query the lookup table using join column values from the CDC row.

        Builds a SELECT query like:
            SELECT col1, col2 FROM schema.table WHERE join_col1 = ? AND join_col2 = ?

        Returns the first matching row as a dict, or None.
        """
        if not lookup.join_columns:
            return None

        # Build the list of columns to select
        select_cols = [fm.lookup_column for fm in lookup.field_mappings]
        if not select_cols:
            return None

        # Build WHERE clause and parameter values
        where_parts = []
        params = []
        for jc in lookup.join_columns:
            value = row.get(jc.source_column)
            if value is None:
                logger.debug("Join column %s is NULL, skipping lookup", jc.source_column)
                return None
            where_parts.append(f"{jc.lookup_column} = ?")
            params.append(value)

        table_ref = f"{lookup.lookup_schema}.{lookup.lookup_table}"
        sql = f"SELECT {', '.join(select_cols)} FROM {table_ref} WHERE {' AND '.join(where_parts)}"

        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            cursor.execute(sql, params)
            row_data = cursor.fetchone()
            cursor.close()

            if not row_data:
                return None

            # Map positional results to column names
            return dict(zip(select_cols, row_data))

        except Exception:
            logger.warning("Lookup query failed: %s params=%s", sql, params, exc_info=True)
            return None
