"""ClickHouseWriter — per-event-type raw-table persistence.

Reuses the connection style of ct_event_store's ClickHouseSink, but creates and
writes one `<event_type>_raw` table per type, with columns derived from config.
"""

import logging

import clickhouse_connect

from schema import (
    build_alter_add_column_sql,
    build_alter_platform_columns_sql,
    build_create_current_table_sql,
    build_create_table_sql,
    build_current_backfill_sql,
    build_current_mv_sql,
    current_table_name,
    event_to_row,
    raw_table_name,
    slug,
)

logger = logging.getLogger(__name__)


class ClickHouseWriter:
    def __init__(self, config):
        self._config = config
        self._database = config.clickhouse_database
        self._client = self._connect()

    def _connect(self):
        cfg = self._config
        if not cfg.clickhouse_host:
            raise RuntimeError("CLICKHOUSE_HOST is not set")
        if not cfg.clickhouse_user:
            raise RuntimeError("CLICKHOUSE_USER is not set")
        if not cfg.clickhouse_password:
            raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
        logger.info(
            "Connecting to ClickHouse host=%s db=%s user=%s secure=%s",
            cfg.clickhouse_host, cfg.clickhouse_database, cfg.clickhouse_user, cfg.clickhouse_secure,
        )
        return clickhouse_connect.get_client(
            host=cfg.clickhouse_host,
            port=cfg.clickhouse_port,
            username=cfg.clickhouse_user,
            password=cfg.clickhouse_password,
            database=cfg.clickhouse_database,
            secure=cfg.clickhouse_secure,
        )

    def ensure_database(self) -> None:
        self._client.command(f"CREATE DATABASE IF NOT EXISTS {self._database}")

    def ensure_table(self, event_type: str, fields: list[dict]) -> None:
        table = raw_table_name(event_type)
        self._client.command(build_create_table_sql(self._database, table, fields))
        existing = self._existing_columns(table)
        for sql in build_alter_platform_columns_sql(self._database, table, existing):
            self._client.command(sql)
        for f in fields:
            if slug(f["name"]) not in existing:
                self._client.command(
                    build_alter_add_column_sql(self._database, table, f["name"], f["type"])
                )

    def _existing_columns(self, table: str) -> set[str]:
        result = self._client.query(
            "SELECT name FROM system.columns WHERE database = %(db)s AND table = %(t)s",
            parameters={"db": self._database, "t": table},
        )
        return {r[0] for r in result.result_rows}

    def _table_exists(self, table: str) -> bool:
        result = self._client.query(
            "SELECT name FROM system.tables WHERE database = %(db)s AND name = %(t)s",
            parameters={"db": self._database, "t": table},
        )
        return len(result.result_rows) > 0

    def ensure_current(self, event_type: str, fields: list[dict],
                       entity_key: list[str], version_field: str | None) -> None:
        if not entity_key:
            logger.warning("Skipping current table for '%s': empty entity key", event_type)
            return
        table = current_table_name(event_type)
        newly = not self._table_exists(table)
        self._client.command(
            build_create_current_table_sql(self._database, event_type, fields, entity_key)
        )
        self._client.command(
            build_current_mv_sql(self._database, event_type, fields, version_field)
        )
        if newly:
            self._client.command(
                build_current_backfill_sql(self._database, event_type, fields, version_field)
            )
            logger.info("Backfilled current table for '%s'", event_type)

    def insert_batch(self, event_type: str, fields: list[dict], events: list[dict]) -> None:
        if not events:
            return
        table = raw_table_name(event_type)
        # columns are derived from the type's fixed fields, so they're the same for every event in the batch
        columns, _ = event_to_row(events[0], fields)
        rows = [event_to_row(e, fields)[1] for e in events]
        self._client.insert(table, rows, column_names=columns)

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass
