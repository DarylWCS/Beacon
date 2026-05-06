"""Postgres sink — full_refresh and incremental load modes.

Previously inlined in runner.py. Same behavior, just moved behind the Sink
interface so a Snowflake (or other) sink can plug in alongside.
"""

import logging

from db import get_data_connection
from ddl import (
    create_staging_table,
    create_target_table,
    insert_rows,
    swap_staging_into_target,
    table_exists,
    upsert_rows,
)
from sinks.base import RunContext

logger = logging.getLogger(__name__)


def _safe_rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:
        pass


class PostgresSink:
    def __init__(self, config) -> None:
        self._config = config
        self._conn = None

    def open(self) -> None:
        if self._conn is None:
            self._conn = get_data_connection(self._config)

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    # ------------------------------------------------------------------

    def begin_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode not in ("full_refresh", "incremental"):
            raise ValueError(
                f"PostgresSink does not support load_mode={feed.load_mode!r}"
            )
        if not feed.columns:
            raise ValueError(f"Feed {feed.name} has no column mappings")

        conn = self._conn
        assert conn is not None

        if feed.auto_create_target and not table_exists(
            conn, feed.target_schema, feed.target_table
        ):
            create_target_table(
                conn, feed.target_schema, feed.target_table, feed.columns
            )
            conn.commit()

        if feed.load_mode == "full_refresh":
            create_staging_table(
                conn,
                feed.target_schema,
                feed.target_table,
                self._staging_name(feed),
                feed.columns,
            )
            conn.commit()
        elif feed.load_mode == "incremental":
            if not feed.primary_key_columns:
                raise ValueError(
                    f"Feed {feed.name} has load_mode=incremental but no primary_key_columns"
                )

    def write_batch(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        conn = self._conn
        assert conn is not None
        try:
            if feed.load_mode == "full_refresh":
                written = insert_rows(
                    conn,
                    feed.target_schema,
                    self._staging_name(feed),
                    feed.columns,
                    rows,
                )
            else:
                written = upsert_rows(
                    conn,
                    feed.target_schema,
                    feed.target_table,
                    feed.columns,
                    feed.primary_key_columns,
                    rows,
                )
            conn.commit()
            return written
        except Exception:
            _safe_rollback(conn)
            raise

    def commit_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode != "full_refresh":
            return
        conn = self._conn
        assert conn is not None
        swap_staging_into_target(
            conn,
            feed.target_schema,
            feed.target_table,
            self._staging_name(feed),
        )

    def rollback_run(self, feed, ctx: RunContext) -> None:
        if feed.load_mode != "full_refresh":
            return
        conn = self._conn
        if conn is None:
            return
        _safe_rollback(conn)
        cur = conn.cursor()
        try:
            cur.execute(
                f'DROP TABLE IF EXISTS "{feed.target_schema}"."{self._staging_name(feed)}"'
            )
            conn.commit()
        except Exception:
            logger.warning("Failed to drop staging table during rollback", exc_info=True)
            _safe_rollback(conn)
        finally:
            cur.close()

    # ------------------------------------------------------------------

    @staticmethod
    def _staging_name(feed) -> str:
        return f"{feed.target_table}__stg"
