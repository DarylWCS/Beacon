"""CDC Business Event Service -- polls DB2 CD tables and emits business events to Redis."""

import json
import logging
import signal
import sys
import time
from dataclasses import dataclass

import ibm_db
import redis

from config import Config
from mapping_loader import MappingLoader
from transformer import transform_debezium_message, DEBEZIUM_OPS, LookupExecutor

logger = logging.getLogger(__name__)

OP_MAP = {"I": "c", "U": "u", "D": "d"}


@dataclass
class CDTable:
    source_schema: str
    source_table: str
    cd_schema: str
    cd_table: str
    data_columns: list[str]
    before_columns: list[str]
    last_commitseq: bytes | None = None
    last_intentseq: bytes | None = None


def _serialize(val):
    """Make a value JSON-serializable."""
    if val is None:
        return None
    if isinstance(val, bytes):
        return val.hex()
    if isinstance(val, (int, float, str, bool)):
        return val
    return str(val)


class CDCBusinessEventService:
    """Polls DB2 CD tables, applies CDC mappings, and publishes business events to Redis."""

    def __init__(self, config: Config, lookup_executor: LookupExecutor | None = None):
        self._config = config
        self._running = False
        self._lookup_executor = lookup_executor

        self._loader = MappingLoader(
            api_url=config.ct_api_url,
            refresh_interval_s=config.mapping_refresh_interval_s,
        )

        self._redis = redis.from_url(config.redis_url, decode_responses=True)

        self._db2_conn = None
        self._cd_tables: list[CDTable] = []

        self._total_polled = 0
        self._total_produced = 0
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

    # -- CD table discovery ---

    def _discover_cd_tables(self):
        """Look up CD table names from IBMSNAP_REGISTER and introspect columns."""
        table_list = ",".join(f"'{t.split('.')[-1]}'" for t in self._config.source_tables)
        schema_list = ",".join(f"'{t.split('.')[0]}'" for t in self._config.source_tables)

        sql = (
            f"SELECT SOURCE_OWNER, SOURCE_TABLE, CD_OWNER, CD_TABLE "
            f"FROM {self._config.control_schema}.IBMSNAP_REGISTER "
            f"WHERE SOURCE_OWNER IN ({schema_list}) "
            f"AND SOURCE_TABLE IN ({table_list})"
        )
        stmt = ibm_db.exec_immediate(self._db2_conn, sql)

        registrations = []
        row = ibm_db.fetch_assoc(stmt)
        while row:
            registrations.append(row)
            row = ibm_db.fetch_assoc(stmt)

        for reg in registrations:
            cd_schema = reg["CD_OWNER"].strip()
            cd_table = reg["CD_TABLE"].strip()
            source_schema = reg["SOURCE_OWNER"].strip()
            source_table = reg["SOURCE_TABLE"].strip()

            col_sql = (
                f"SELECT COLNAME FROM SYSCAT.COLUMNS "
                f"WHERE TABSCHEMA = '{cd_schema}' AND TABNAME = '{cd_table}' "
                f"ORDER BY COLNO"
            )
            col_stmt = ibm_db.exec_immediate(self._db2_conn, col_sql)

            all_cols = []
            col_row = ibm_db.fetch_assoc(col_stmt)
            while col_row:
                all_cols.append(col_row["COLNAME"].strip())
                col_row = ibm_db.fetch_assoc(col_stmt)

            system_cols = {"IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION"}
            data_cols = []
            before_cols = []
            for col in all_cols:
                if col in system_cols:
                    continue
                if col.startswith("X") and col[1:] in [c for c in all_cols if c not in system_cols and not c.startswith("X")]:
                    before_cols.append(col)
                elif not col.startswith("X"):
                    data_cols.append(col)
                else:
                    data_cols.append(col)

            cdt = CDTable(
                source_schema=source_schema,
                source_table=source_table,
                cd_schema=cd_schema,
                cd_table=cd_table,
                data_columns=data_cols,
                before_columns=before_cols,
            )
            self._cd_tables.append(cdt)

            logger.info(
                "Discovered CD table %s.%s -> %s.%s (%d data cols, %d before cols)",
                cd_schema, cd_table, source_schema, source_table,
                len(data_cols), len(before_cols),
            )

        if not self._cd_tables:
            logger.error(
                "No CD tables found in %s.IBMSNAP_REGISTER for configured tables",
                self._config.control_schema,
            )

    def _init_offsets(self):
        """Read the current max COMMITSEQ for each CD table so we only process new changes."""
        for cdt in self._cd_tables:
            sql = (
                f"SELECT IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ "
                f"FROM {cdt.cd_schema}.{cdt.cd_table} "
                f"ORDER BY IBMSNAP_COMMITSEQ DESC, IBMSNAP_INTENTSEQ DESC "
                f"FETCH FIRST 1 ROW ONLY"
            )
            try:
                stmt = ibm_db.exec_immediate(self._db2_conn, sql)
                row = ibm_db.fetch_assoc(stmt)
                if row:
                    cdt.last_commitseq = row["IBMSNAP_COMMITSEQ"]
                    cdt.last_intentseq = row["IBMSNAP_INTENTSEQ"]
                    logger.info(
                        "Initialized offset for %s.%s: commitseq=%s",
                        cdt.cd_schema, cdt.cd_table,
                        cdt.last_commitseq.hex() if cdt.last_commitseq else "none",
                    )
                else:
                    logger.info("No existing rows in %s.%s -- will capture all new changes", cdt.cd_schema, cdt.cd_table)
            except Exception:
                logger.warning("Failed to read initial offset for %s.%s", cdt.cd_schema, cdt.cd_table, exc_info=True)

    # -- Polling + transform ---

    def _poll_cd_table(self, cdt: CDTable) -> int:
        """Poll a single CD table for new changes. Returns number of business events published."""
        if cdt.last_commitseq is not None:
            sql = (
                f"SELECT * FROM {cdt.cd_schema}.{cdt.cd_table} "
                f"WHERE (IBMSNAP_COMMITSEQ > ? ) "
                f"   OR (IBMSNAP_COMMITSEQ = ? AND IBMSNAP_INTENTSEQ > ?) "
                f"ORDER BY IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ"
            )
            stmt = ibm_db.prepare(self._db2_conn, sql)
            ibm_db.bind_param(stmt, 1, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 2, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 3, cdt.last_intentseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.execute(stmt)
        else:
            sql = (
                f"SELECT * FROM {cdt.cd_schema}.{cdt.cd_table} "
                f"ORDER BY IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ"
            )
            stmt = ibm_db.exec_immediate(self._db2_conn, sql)

        count = 0
        row = ibm_db.fetch_assoc(stmt)
        while row:
            self._total_polled += 1
            count += self._process_cd_row(row, cdt)

            cdt.last_commitseq = row["IBMSNAP_COMMITSEQ"]
            cdt.last_intentseq = row["IBMSNAP_INTENTSEQ"]

            row = ibm_db.fetch_assoc(stmt)

        return count

    def _process_cd_row(self, row: dict, cdt: CDTable) -> int:
        """Process a single CD row: build envelope, apply mappings, publish business events."""
        raw_op = row.get("IBMSNAP_OPERATION", "").strip()
        op = OP_MAP.get(raw_op)
        if not op:
            return 0

        operation = DEBEZIUM_OPS[op]

        # Build after-image
        after = {col: _serialize(row.get(col)) for col in cdt.data_columns}

        # Build before-image from X-prefixed columns
        before = {xcol[1:]: _serialize(row.get(xcol)) for xcol in cdt.before_columns}

        # Look up matching mappings
        mappings = self._loader.lookup(cdt.source_schema, cdt.source_table, operation)
        if not mappings:
            self._total_skipped += 1
            return 0

        # Build internal Debezium envelope (reuses transform_event unchanged)
        ts_ms = int(time.time() * 1000)
        envelope = {
            "op": op,
            "ts_ms": ts_ms,
            "source": {
                "schema": cdt.source_schema,
                "table": cdt.source_table,
                "ts_ms": ts_ms,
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

        # Transform through all matching mappings
        events = transform_debezium_message(envelope, mappings, self._lookup_executor)

        # Publish business events
        for event in events:
            try:
                self._redis.xadd(self._config.output_stream, {"data": json.dumps(event)})
                self._total_produced += 1
            except Exception:
                logger.error("Failed to publish to %s", self._config.output_stream, exc_info=True)
                self._total_errors += 1

        return len(events)

    # -- Main loop ---

    def run(self):
        self._running = True

        # Connect to DB2 for polling
        self._connect_db2()
        self._discover_cd_tables()
        self._init_offsets()

        # Load CDC mappings
        self._loader.refresh()
        if not self._loader.mappings:
            logger.warning("No active CDC mappings found -- will retry on next refresh")

        logger.info(
            "CDC Business Event Service started -- polling %d CD tables every %.1fs",
            len(self._cd_tables), self._config.poll_interval_s,
        )

        try:
            while self._running:
                total = 0
                for cdt in self._cd_tables:
                    try:
                        n = self._poll_cd_table(cdt)
                        total += n
                    except Exception:
                        logger.error("Error polling %s.%s", cdt.cd_schema, cdt.cd_table, exc_info=True)
                        try:
                            self._connect_db2()
                        except Exception:
                            logger.error("DB2 reconnect failed", exc_info=True)

                if total > 0:
                    logger.info(
                        "Published %d business events (total=%d, polled=%d, skipped=%d)",
                        total, self._total_produced, self._total_polled, self._total_skipped,
                    )

                time.sleep(self._config.poll_interval_s)

        except KeyboardInterrupt:
            logger.info("Interrupted")
        finally:
            self.stop()

    def stop(self):
        self._running = False
        logger.info(
            "Shutting down -- produced=%d polled=%d skipped=%d errors=%d",
            self._total_produced, self._total_polled, self._total_skipped, self._total_errors,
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
