"""ClickHouse sinks for the two replica tables.

RawSink     -> <t>_raw      append-only MergeTree, every change row (only when keep_history)
CurrentSink -> <t>_current  ReplacingMergeTree(_commitseq, is_deleted), latest row per key,
                            deletes as is_deleted=1 and dropped by FINAL

Both insert as JSONEachRow so the server parses the JSON-typed values from the stream
(date/decimal strings, big integers) into the mapped column types, and both pass an
insert_deduplication_token derived from the Redis message-id range so a retried batch
(crash between insert and XACK) is dropped by ClickHouse rather than duplicated.
"""

import json
import os
import logging
from typing import Callable

import clickhouse_connect

from connections import ClickHouseTarget, target_for
from loader import Feed
from message import ReplicaRow, ch_datetime, map_row
from schema import (
    CURRENT_META,
    CURRENT_META_DDL,
    RAW_META,
    RAW_META_DDL,
    TENANT_COLUMN,
    _q,
    build_add_column,
    build_add_meta_column,
    build_current_ddl,
    build_raw_ddl,
    current_table,
    meta_columns,
    meta_defs,
    raw_table,
)

logger = logging.getLogger(__name__)


def connect(cfg, target: ClickHouseTarget | None = None):
    """Open a client for `target`, defaulting to the writer's own environment."""
    t = target or ClickHouseTarget.from_config(cfg)
    if not t.host:
        raise RuntimeError("CLICKHOUSE_HOST is not set")
    if not t.user:
        raise RuntimeError("CLICKHOUSE_USER is not set")
    if not t.password:
        raise RuntimeError("CLICKHOUSE_PASSWORD is not set")
    logger.info(
        "Connecting to ClickHouse host=%s port=%s user=%s secure=%s",
        t.host, t.port, t.user, t.secure,
    )
    # No database= here: the target database may not exist yet, and connecting into a
    # missing one fails before CREATE DATABASE can run (the ct_event_store bug).
    return clickhouse_connect.get_client(
        host=t.host,
        port=t.port,
        username=t.user,
        password=t.password,
        secure=t.secure,
        # A 20,000-row JSONEachRow batch of a wide table is tens of MB; over a slow or
        # flaky uplink to ClickHouse Cloud the default socket timeout tripped mid-upload
        # ("The write operation timed out", 4 Oct 2026) and the batch retried for ever.
        # urllib3 sends the request body under the *connect* timeout, not the read one,
        # so connect_timeout must be as generous as send_receive_timeout or a slow
        # upload still dies at 30s and the retried batch only grows (9 Oct 2026).
        send_receive_timeout=int(os.getenv("CLICKHOUSE_TIMEOUT_S", "900")),
        connect_timeout=int(os.getenv("CLICKHOUSE_TIMEOUT_S", "900")),
    )


def dedup_token(group: str, table: str, msg_ids: list[str]) -> str:
    """Stable for the same set of Redis entries regardless of arrival order."""
    ids = sorted(msg_ids)
    return f"{group}:{table}:{ids[0]}:{ids[-1]}:{len(ids)}"


def collapse_latest(rows: list[ReplicaRow], pk_cols: tuple[str, ...], mapped: Callable[[ReplicaRow], dict]) -> list[ReplicaRow]:
    """Keep the highest (commitseq, intentseq) row per primary key.

    Two changes to one row inside one transaction share a commitseq; ReplacingMergeTree
    has a single version column, so the writer resolves the tie before insert. Safe
    because the poller never splits a commit across batches.
    """
    best: dict[tuple, ReplicaRow] = {}
    for r in rows:
        m = mapped(r)
        key = tuple(m.get(c) for c in pk_cols)
        cur = best.get(key)
        if cur is None or r.seq > cur.seq:
            best[key] = r
    return list(best.values())


class _Sink:
    def __init__(self, cfg, client, connection_client=None):
        self._cfg = cfg
        self._client = client                 # the environment default
        self._connections = connection_client
        self._group = cfg.consumer_group
        # One client per distinct destination, keyed by value: editing a connection in
        # the UI changes the key, so the next flush opens a client for the new server
        # instead of quietly reusing the old one.
        self._clients: dict[tuple, object] = {}

    def client_for(self, feed: Feed):
        """The client this feed's rows belong on, or None if it cannot be determined."""
        target = target_for(feed, self._connections, self._cfg)
        if target is None:
            return None
        if target == ClickHouseTarget.from_config(self._cfg):
            return self._client
        cached = self._clients.get(target.key)
        if cached is None:
            cached = connect(self._cfg, target)
            self._clients[target.key] = cached
            logger.info("Feed '%s' uses its own connection: %r", feed.name, target)
        return cached

    # -- schema ---

    def _table_exists(self, client, db: str, table: str) -> bool:
        res = client.query(
            "SELECT 1 FROM system.tables WHERE database = %(db)s AND name = %(t)s",
            parameters={"db": db, "t": table},
        )
        return len(res.result_rows) > 0

    def _existing_columns(self, client, db: str, table: str) -> set[str]:
        res = client.query(
            "SELECT name FROM system.columns WHERE database = %(db)s AND table = %(t)s",
            parameters={"db": db, "t": table},
        )
        return {r[0] for r in res.result_rows}

    def _ensure(self, feed: Feed, table: str, ddl: list[str], meta_ddl: dict[str, str]) -> None:
        """ddl[0] creates the table; the rest are views. Order matters: the table first,
        then any drift ALTERs, then the views -- ClickHouse fixes a view's column list at
        creation, so views must be (re)built after the table has all its columns."""
        create_table, *views = ddl
        client = self.client_for(feed)
        if client is None:
            raise RuntimeError(
                f"feed {feed.name!r} names target connection {feed.target_connection_id} "
                f"which could not be resolved from the Config API"
            )
        client.command(f"CREATE DATABASE IF NOT EXISTS {_q(feed.target_schema)}")
        client.command(create_table)
        # schema drift: a column added to the feed mapping after the table was created
        existing = self._existing_columns(client, feed.target_schema, table)
        for col in feed.columns:
            if col.target_column not in existing:
                client.command(build_add_column(feed, table, col))
                logger.info("Added column %s to %s.%s", col.target_column, feed.target_schema, table)
        # plumbing drift: a table built by an older writer, missing tenant_id or _commit_ts.
        # The ALTER keeps inserts working; only a rebuild can change the sorting key or the
        # engine, so say so rather than letting the table look up to date.
        stale = [(n, t) for n, t in meta_defs(feed, meta_ddl) if n not in existing]
        for name, col_ddl in stale:
            client.command(build_add_meta_column(feed, table, name, col_ddl))
        if stale:
            # `existing` is read after CREATE ... IF NOT EXISTS, so a missing plumbing
            # column can only mean the table was already there and predates this writer.
            logger.warning(
                "%s.%s predates the current replica shape (added %s). Its sorting key and "
                "engine are still the old ones -- rebuild it with scripts/rebuild_replica_tables.py",
                feed.target_schema, table, ", ".join(n for n, _ in stale),
            )
        for sql in views:
            client.command(sql)

    # -- insert ---

    def _insert(self, feed: Feed, table: str, columns: list[str], rows: list[dict], msg_ids: list[str]) -> None:
        client = self.client_for(feed)
        if client is None:
            # Raising leaves the batch unacked, so it retries once the connection
            # resolves again rather than landing in the wrong server.
            raise RuntimeError(
                f"feed {feed.name!r} names target connection {feed.target_connection_id} "
                f"which could not be resolved from the Config API"
            )
        body = "\n".join(json.dumps(r, default=str) for r in rows).encode("utf-8")
        client.raw_insert(
            f"{_q(feed.target_schema)}.{_q(table)}",
            column_names=columns,
            insert_block=body,
            fmt="JSONEachRow",
            settings={
                "insert_deduplication_token": dedup_token(self._group, table, msg_ids),
                "date_time_input_format": "best_effort",
            },
        )


class RawSink(_Sink):
    mode = "raw"

    def wants(self, feed: Feed) -> bool:
        return feed.keep_history

    def table(self, feed: Feed) -> str:
        return raw_table(feed)

    def ensure(self, feed: Feed) -> None:
        if not self.wants(feed):
            return
        self._ensure(feed, raw_table(feed), build_raw_ddl(feed), RAW_META_DDL)

    def insert(self, feed: Feed, items: list[tuple[str, ReplicaRow]]) -> int:
        if not items:
            return 0
        ordered = sorted(items, key=lambda it: it[1].seq)
        meta = meta_columns(feed, RAW_META)
        rows = []
        for _, r in ordered:
            d = map_row(feed, r)
            if TENANT_COLUMN in meta:
                d[TENANT_COLUMN] = self._cfg.tenant_id
            d["_op"] = r.op
            d["_commitseq"] = r.commitseq
            d["_intentseq"] = r.intentseq
            d["_commit_ts"] = ch_datetime(r.commit_ts)
            d["_captured_at"] = ch_datetime(r.captured_at)
            rows.append(d)
        columns = [c.target_column for c in feed.columns] + meta
        self._insert(feed, raw_table(feed), columns, rows, [m for m, _ in items])
        return len(rows)


class CurrentSink(_Sink):
    mode = "current"

    def wants(self, feed: Feed) -> bool:
        return True

    def table(self, feed: Feed) -> str:
        return current_table(feed)

    def ensure(self, feed: Feed) -> None:
        self._ensure(feed, current_table(feed), build_current_ddl(feed), CURRENT_META_DDL)

    def insert(self, feed: Feed, items: list[tuple[str, ReplicaRow]]) -> int:
        if not items:
            return 0
        latest = collapse_latest([r for _, r in items], feed.primary_key_columns, lambda r: map_row(feed, r))
        meta = meta_columns(feed, CURRENT_META)
        rows = []
        for r in sorted(latest, key=lambda r: r.seq):
            d = map_row(feed, r)
            if TENANT_COLUMN in meta:
                d[TENANT_COLUMN] = self._cfg.tenant_id
            d["_commitseq"] = r.commitseq
            d["is_deleted"] = 1 if r.op == "D" else 0
            d["_commit_ts"] = ch_datetime(r.commit_ts)
            d["_captured_at"] = ch_datetime(r.captured_at)
            rows.append(d)
        columns = [c.target_column for c in feed.columns] + meta
        # token from the *uncollapsed* message ids so a retry of the same Redis batch matches
        self._insert(feed, current_table(feed), columns, rows, [m for m, _ in items])
        return len(rows)


def make_sink(cfg, client, connection_client=None):
    kind = RawSink if cfg.sink_mode == "raw" else CurrentSink
    return kind(cfg, client, connection_client)
