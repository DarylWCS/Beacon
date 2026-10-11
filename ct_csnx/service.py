"""CDC Business Event Service -- polls DB2 CD tables and emits business events to Redis.

Each CD row is read from DB2 once and fanned out to two independent paths:
  * business events   -- CDC mappings from ct-api transform the row; published to `ct.events`
  * replica rows      -- if the source table is an enabled batch feed with load_mode=cdc,
                         the raw row image is published to `ct.replica` for the ClickHouse
                         replica writers

Offsets are persisted per CD table (Redis hash) and advanced only after both publishes
for a batch succeed, and only at a commit boundary. See docs/superpowers/specs/
2026-09-12-cdc-replica-feeds-design.md.
"""

import json
import logging
import signal
import sys
import time
from datetime import datetime, timezone

import ibm_db
import redis

from cd_registry import CDTable, CDTableRegistry
from config import Config
from mapping_loader import MappingLoader
from offsets import RedisOffsetStore
from poll import (
    COMMIT_TS_COLUMN,
    OP_MAP,
    after_image,
    before_image,
    build_replica_message,
    trim_partial_commit,
)
from replica_feed_loader import ReplicaFeedLoader
from transformer import DEBEZIUM_OPS, LookupExecutor, transform_debezium_message

logger = logging.getLogger(__name__)


class CDCBusinessEventService:
    """Polls DB2 CD tables, applies CDC mappings, publishes business events and replica rows."""

    def __init__(self, config: Config, lookup_executor: LookupExecutor | None = None):
        self._config = config
        self._running = False
        self._lookup_executor = lookup_executor

        self._loader = MappingLoader(
            api_url=config.ct_api_url,
            refresh_interval_s=config.mapping_refresh_interval_s,
        )
        self._replica_feeds = ReplicaFeedLoader(
            api_url=config.ct_api_url,
            refresh_interval_s=config.mapping_refresh_interval_s,
        )

        self._redis = redis.from_url(config.redis_url, decode_responses=True)
        self._offsets = RedisOffsetStore(self._redis, config.offsets_key)
        self._registry = CDTableRegistry(config.control_schema)

        self._db2_conn = None
        self._last_reconcile: float = 0

        self._total_polled = 0
        self._total_produced = 0
        self._total_replicated = 0
        self._total_skipped = 0
        self._total_errors = 0

    # -- DB2 connection ---

    def _connect_db2(self):
        from dsn_resolver import resolve_db2_dsn
        dsn = resolve_db2_dsn(self._config)
        logger.info("Connecting to DB2...")
        self._db2_conn = ibm_db.connect(dsn, "", "")
        ibm_db.exec_immediate(self._db2_conn, "SET CURRENT ISOLATION = UR")
        logger.info("DB2 connected (isolation=UR)")

    # -- Config reconcile ---

    def _wanted_tables(self) -> set[tuple[str, str]]:
        wanted: set[tuple[str, str]] = set()
        for t in self._config.source_tables:
            if "." in t:
                schema, table = t.split(".", 1)
                wanted.add((schema.upper(), table.upper()))
        for m in self._loader.mappings:
            wanted.add((m.source_schema.upper(), m.source_table.upper()))
        wanted |= self._replica_feeds.tables()
        return wanted

    def _reconcile(self, force: bool = False) -> None:
        if not force and time.monotonic() - self._last_reconcile < self._config.mapping_refresh_interval_s:
            return
        self._loader.refresh()
        self._replica_feeds.refresh()
        added, removed = self._registry.reconcile(self._db2_conn, self._wanted_tables(), self._offsets)
        self._last_reconcile = time.monotonic()
        if added or removed:
            logger.info(
                "Reconciled CD tables: +%d -%d (now polling %d)",
                len(added), len(removed), len(self._registry.active()),
            )

    # -- Polling ---

    def _select_cd(self, cdt: CDTable) -> str:
        """SELECT list and FROM for a CD-table poll, with the commit time joined in.

        IBMSNAP_COMMITSEQ identifies the transaction, and IBMSNAP_UOW records when that
        transaction committed. Without the join the only timestamp available is when the
        poller happened to read the row, which is what `_raw` would then partition and
        expire by. LEFT OUTER because Capture prunes IBMSNAP_UOW: a missing row must cost
        the timestamp, not the change.
        """
        return (
            f"SELECT c.*, u.IBMSNAP_LOGMARKER AS {COMMIT_TS_COLUMN} "
            f"FROM {cdt.cd_schema}.{cdt.cd_table} c "
            f"LEFT OUTER JOIN {self._config.control_schema}.IBMSNAP_UOW u "
            f"ON u.IBMSNAP_COMMITSEQ = c.IBMSNAP_COMMITSEQ"
        )

    def _fetch_rows(self, cdt: CDTable) -> list[dict]:
        """Bounded fetch of new CD rows, never ending mid-commit."""
        limit = self._config.replica_batch_rows
        order = "ORDER BY c.IBMSNAP_COMMITSEQ, c.IBMSNAP_INTENTSEQ"
        if cdt.last_commitseq is not None:
            sql = (
                f"{self._select_cd(cdt)} "
                f"WHERE (c.IBMSNAP_COMMITSEQ > ?) OR (c.IBMSNAP_COMMITSEQ = ? AND c.IBMSNAP_INTENTSEQ > ?) "
                f"{order} FETCH FIRST {limit} ROWS ONLY"
            )
            stmt = ibm_db.prepare(self._db2_conn, sql)
            ibm_db.bind_param(stmt, 1, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 2, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 3, cdt.last_intentseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.execute(stmt)
        else:
            stmt = ibm_db.exec_immediate(
                self._db2_conn,
                f"{self._select_cd(cdt)} {order} FETCH FIRST {limit} ROWS ONLY",
            )

        rows = []
        row = ibm_db.fetch_assoc(stmt)
        while row:
            rows.append(row)
            row = ibm_db.fetch_assoc(stmt)

        rows, cut = trim_partial_commit(rows, limit)
        if not rows and cut is not None:
            # A single commit bigger than the batch limit: read it whole.
            logger.info(
                "%s.%s: commit %s exceeds REPLICA_BATCH_ROWS=%d; reading it unbounded",
                cdt.cd_schema, cdt.cd_table, cut.hex(), limit,
            )
            stmt = ibm_db.prepare(
                self._db2_conn,
                f"{self._select_cd(cdt)} WHERE c.IBMSNAP_COMMITSEQ = ? ORDER BY c.IBMSNAP_INTENTSEQ",
            )
            ibm_db.bind_param(stmt, 1, cut, ibm_db.SQL_PARAM_INPUT)
            ibm_db.execute(stmt)
            rows = []
            row = ibm_db.fetch_assoc(stmt)
            while row:
                rows.append(row)
                row = ibm_db.fetch_assoc(stmt)
        return rows

    def _events_for_row(self, row: dict, cdt: CDTable, op: str) -> list[dict]:
        """Apply CDC mappings to one CD row. Returns business events (not yet published)."""
        operation = DEBEZIUM_OPS[op]
        mappings = self._loader.lookup(cdt.source_schema, cdt.source_table, operation)
        if not mappings:
            return []

        after = after_image(row, cdt.data_columns)
        before = before_image(row, cdt.before_columns)

        ts_ms = int(time.time() * 1000)
        envelope = {
            "op": op,
            "ts_ms": ts_ms,
            "source": {"schema": cdt.source_schema, "table": cdt.source_table, "ts_ms": ts_ms},
            # identity of the CD row, used to derive a deterministic event_id
            "cd": {
                "schema": cdt.cd_schema,
                "table": cdt.cd_table,
                "commitseq": row["IBMSNAP_COMMITSEQ"].hex(),
                "intentseq": row["IBMSNAP_INTENTSEQ"].hex(),
            },
        }
        if op == "d":
            envelope["before"] = before if before else after
            envelope["after"] = None
        elif op == "c":
            envelope["before"] = None
            envelope["after"] = after
        else:
            envelope["before"] = before if before else None
            envelope["after"] = after

        return transform_debezium_message(envelope, mappings, self._lookup_executor,
                                          tenant_id=self._config.tenant_id)

    def _poll_cd_table(self, cdt: CDTable) -> tuple[int, int]:
        """Poll one CD table. Returns (business events published, replica rows published)."""
        rows = self._fetch_rows(cdt)
        if not rows:
            return 0, 0

        feed = self._replica_feeds.lookup(cdt.source_schema, cdt.source_table)
        captured_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        events: list[dict] = []
        replica: list[dict] = []
        for row in rows:
            self._total_polled += 1
            raw_op = (row.get("IBMSNAP_OPERATION") or "").strip()
            op = OP_MAP.get(raw_op)
            if not op:
                continue
            row_events = self._events_for_row(row, cdt, op)
            if row_events:
                events.extend(row_events)
            else:
                self._total_skipped += 1
            if feed is not None:
                replica.append(build_replica_message(
                    feed.id, cdt.source_schema, cdt.source_table,
                    cdt.data_columns, cdt.before_columns, row, raw_op, captured_at,
                ))

        # Publish both paths, then persist the offset. A failure here leaves the offset
        # where it was, so the batch is re-read next cycle (at-least-once).
        if events:
            pipe = self._redis.pipeline(transaction=False)
            for event in events:
                pipe.xadd(self._config.output_stream, {"data": json.dumps(event)})
            pipe.execute()
            self._total_produced += len(events)
        if replica:
            pipe = self._redis.pipeline(transaction=False)
            for msg in replica:
                pipe.xadd(
                    self._config.replica_stream, {"data": json.dumps(msg)},
                    maxlen=self._config.replica_stream_maxlen, approximate=True,
                )
            pipe.execute()
            self._total_replicated += len(replica)

        last = rows[-1]
        self._offsets.set(cdt.cd_schema, cdt.cd_table, last["IBMSNAP_COMMITSEQ"], last["IBMSNAP_INTENTSEQ"])
        cdt.last_commitseq = last["IBMSNAP_COMMITSEQ"]
        cdt.last_intentseq = last["IBMSNAP_INTENTSEQ"]
        self._write_status(cdt, rows=len(rows), replica_rows=len(replica), error=None)
        return len(events), len(replica)

    def _write_status(self, cdt: CDTable, rows: int, replica_rows: int, error: str | None) -> None:
        try:
            self._redis.hset(
                self._config.status_key,
                f"{cdt.cd_schema}.{cdt.cd_table}",
                json.dumps({
                    "source": f"{cdt.source_schema}.{cdt.source_table}",
                    "last_commitseq": cdt.last_commitseq.hex() if cdt.last_commitseq else None,
                    "last_poll_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "rows": rows,
                    "replica_rows": replica_rows,
                    "error": error,
                }),
            )
        except Exception:
            logger.warning("Failed to write status for %s.%s", cdt.cd_schema, cdt.cd_table, exc_info=True)

    # -- Main loop ---

    def run(self):
        self._running = True
        self._connect_db2()
        self._reconcile(force=True)

        if not self._loader.mappings:
            logger.warning("No active CDC mappings found -- will retry on next refresh")
        if not self._registry.active():
            logger.error("No CD tables to poll -- check registrations, mappings and cdc feeds")

        logger.info(
            "CDC Business Event Service started -- polling %d CD tables every %.1fs (batch=%d rows)",
            len(self._registry.active()), self._config.poll_interval_s, self._config.replica_batch_rows,
        )

        try:
            while self._running:
                try:
                    self._reconcile()
                except Exception:
                    logger.exception("Reconcile failed; keeping current table set")

                total_events = 0
                total_replica = 0
                for cdt in self._registry.active():
                    try:
                        n_ev, n_rep = self._poll_cd_table(cdt)
                        total_events += n_ev
                        total_replica += n_rep
                    except Exception as exc:
                        self._total_errors += 1
                        logger.error("Error polling %s.%s", cdt.cd_schema, cdt.cd_table, exc_info=True)
                        self._write_status(cdt, rows=0, replica_rows=0, error=str(exc)[:500])
                        try:
                            self._connect_db2()
                        except Exception:
                            logger.error("DB2 reconnect failed", exc_info=True)

                if total_events or total_replica:
                    logger.info(
                        "Published %d business events, %d replica rows (totals: events=%d replica=%d polled=%d skipped=%d)",
                        total_events, total_replica,
                        self._total_produced, self._total_replicated, self._total_polled, self._total_skipped,
                    )

                time.sleep(self._config.poll_interval_s)

        except KeyboardInterrupt:
            logger.info("Interrupted")
        finally:
            self.stop()

    def stop(self):
        self._running = False
        logger.info(
            "Shutting down -- produced=%d replicated=%d polled=%d skipped=%d errors=%d",
            self._total_produced, self._total_replicated, self._total_polled, self._total_skipped, self._total_errors,
        )
        if self._db2_conn:
            try:
                ibm_db.close(self._db2_conn)
            except Exception:
                pass


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()

    if not config.db2_dsn and not config.source_connection:
        logger.error("Either DB2_DSN or CDC_SOURCE_CONNECTION is required")
        sys.exit(1)

    # Set up DB lookup executor if DB2 connection is configured. Use the SAME
    # resolved DSN as the polling path (resolve_db2_dsn honors CDC_SOURCE_CONNECTION);
    # connecting with the raw env config.db2_dsn would silently disable lookups
    # whenever CDC is configured via a named connection with an empty DB2_DSN.
    lookup_executor = None
    try:
        import ibm_db_dbi
        from dsn_resolver import resolve_db2_dsn
        lookup_dsn = resolve_db2_dsn(config)
        conn = ibm_db_dbi.connect(lookup_dsn)
        from lookup_executor import DbLookupExecutor
        lookup_executor = DbLookupExecutor(lambda: conn)
        logger.info("DB2 lookup executor initialized")
    except ImportError:
        logger.warning("ibm_db_dbi not installed -- lookups will be skipped")
    except Exception:
        logger.warning("Failed to connect to DB2 for lookups -- lookups will be skipped", exc_info=True)

    service = CDCBusinessEventService(config, lookup_executor=lookup_executor)

    def handle_signal(sig, frame):
        logger.info("Received signal %s, stopping...", sig)
        service.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    service.run()


if __name__ == "__main__":
    main()
