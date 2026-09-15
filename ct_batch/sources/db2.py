"""DB2 source — uses ibm_db_dbi (DB-API 2.0) with batched fetch.

source_config shape:
    {
        "schema": "CSNX",
        "table":  "SCWT_ITEM",
        "where":  "STATUS='A'"   # optional, raw SQL fragment
    }
"""

import logging
from typing import Iterator

import ibm_db
import ibm_db_dbi

logger = logging.getLogger(__name__)


def format_db2_type(typename: str, length: int | None, scale: int | None) -> str:
    """Render a SYSCAT.COLUMNS row as a type the UI can map exactly.

    DECIMAL/NUMERIC carry precision and scale (SYSCAT LENGTH is the precision);
    without them the UI could only guess numeric(18,4), which silently rounds a
    DECIMAL(15,5) column. Other types are returned bare, as before.
    """
    t = (typename or "").strip().upper()
    if t in ("DECIMAL", "NUMERIC") and length:
        return f"{t}({int(length)},{int(scale or 0)})"
    return t


class DB2Source:
    def __init__(self, config) -> None:
        self._config = config
        self._raw_conn = None
        self._conn: ibm_db_dbi.Connection | None = None

    def open(self) -> None:
        if self._conn is not None:
            return
        if not self._config.db2_dsn:
            raise RuntimeError("DB2_DSN is not set")
        self._raw_conn = ibm_db.connect(self._config.db2_dsn, "", "")
        self._conn = ibm_db_dbi.Connection(self._raw_conn)

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                logger.warning("Error closing DB2 DBI connection", exc_info=True)
            self._conn = None
            self._raw_conn = None

    def discover_columns(self, source_config: dict) -> list[dict]:
        self.open()
        assert self._conn is not None
        schema = source_config["schema"].upper()
        table = source_config["table"].upper()
        sql = (
            "SELECT COLNAME, TYPENAME, NULLS, LENGTH, SCALE "
            "FROM SYSCAT.COLUMNS "
            "WHERE TABSCHEMA = ? AND TABNAME = ? "
            "ORDER BY COLNO"
        )
        cur = self._conn.cursor()
        try:
            cur.execute(sql, (schema, table))
            return [
                {"name": row[0], "type": format_db2_type(row[1], row[3], row[4]), "nullable": row[2] == "Y"}
                for row in cur.fetchall()
            ]
        finally:
            cur.close()

    def fetch(
        self,
        source_config: dict,
        watermark_column: str | None,
        watermark_value: str | None,
        batch_size: int,
    ) -> Iterator[list[dict]]:
        self.open()
        assert self._conn is not None

        schema = source_config["schema"]
        table = source_config["table"]
        where = source_config.get("where")

        sql = f'SELECT * FROM "{schema}"."{table}"'
        params: list = []
        clauses: list[str] = []
        if where:
            clauses.append(f"({where})")
        if watermark_column and watermark_value is not None:
            clauses.append(f'"{watermark_column}" > ?')
            params.append(watermark_value)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        if watermark_column:
            sql += f' ORDER BY "{watermark_column}" ASC'

        logger.info("DB2 fetch SQL: %s", sql)

        cur = self._conn.cursor()
        try:
            cur.execute(sql, params)
            col_names = [d[0] for d in cur.description]
            while True:
                rows = cur.fetchmany(batch_size)
                if not rows:
                    return
                yield [dict(zip(col_names, r)) for r in rows]
        finally:
            cur.close()
