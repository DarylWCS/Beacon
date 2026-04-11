"""CDC Poller -- reads DB2 SQL Replication CD tables and publishes Debezium-format events to Kafka.

Replaces the Debezium Connect service for DB2 environments using traditional
SQL Replication (ASN) instead of the ASNCDC utilities.

CD table format:
  - IBMSNAP_COMMITSEQ (VARCHAR FOR BIT DATA) -- commit LSN
  - IBMSNAP_INTENTSEQ (VARCHAR FOR BIT DATA) -- intent LSN
  - IBMSNAP_OPERATION (CHAR 1) -- 'I', 'U', 'D'
  - Data columns in pairs: COL (after), XCOL (before)
"""

import json
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass

import ibm_db
from confluent_kafka import Producer

logger = logging.getLogger(__name__)

OP_MAP = {"I": "c", "U": "u", "D": "d"}


@dataclass
class CDTable:
    source_schema: str
    source_table: str
    cd_schema: str
    cd_table: str
    data_columns: list[str]       # after-image column names (without X prefix)
    before_columns: list[str]     # before-image column names (X-prefixed)
    topic: str
    last_commitseq: bytes | None = None
    last_intentseq: bytes | None = None


class CDCPoller:
    def __init__(
        self,
        db2_dsn: str,
        kafka_bootstrap: str,
        topic_prefix: str,
        source_tables: list[str],
        control_schema: str = "ASN",
        poll_interval_s: float = 1.0,
    ):
        self._dsn = db2_dsn
        self._topic_prefix = topic_prefix
        self._source_tables = source_tables
        self._control_schema = control_schema
        self._poll_interval_s = poll_interval_s
        self._running = False

        self._conn = None
        self._cd_tables: list[CDTable] = []

        self._producer = Producer({"bootstrap.servers": kafka_bootstrap})
        self._total_produced = 0
        self._total_errors = 0

    def _connect_db2(self):
        logger.info("Connecting to DB2...")
        self._conn = ibm_db.connect(self._dsn, "", "")
        # Use uncommitted read to avoid lock contention with ASN capture agent
        ibm_db.exec_immediate(self._conn, "SET CURRENT ISOLATION = UR")
        logger.info("DB2 connected (isolation=UR)")

    def _discover_cd_tables(self):
        """Look up CD table names from IBMSNAP_REGISTER and introspect columns."""
        table_list = ",".join(f"'{t.split('.')[-1]}'" for t in self._source_tables)
        schema_list = ",".join(
            f"'{t.split('.')[0]}'" for t in self._source_tables
        )

        sql = (
            f"SELECT SOURCE_OWNER, SOURCE_TABLE, CD_OWNER, CD_TABLE "
            f"FROM {self._control_schema}.IBMSNAP_REGISTER "
            f"WHERE SOURCE_OWNER IN ({schema_list}) "
            f"AND SOURCE_TABLE IN ({table_list})"
        )
        stmt = ibm_db.exec_immediate(self._conn, sql)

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

            # Get column list for this CD table
            col_sql = (
                f"SELECT COLNAME FROM SYSCAT.COLUMNS "
                f"WHERE TABSCHEMA = '{cd_schema}' AND TABNAME = '{cd_table}' "
                f"ORDER BY COLNO"
            )
            col_stmt = ibm_db.exec_immediate(self._conn, col_sql)

            all_cols = []
            col_row = ibm_db.fetch_assoc(col_stmt)
            while col_row:
                all_cols.append(col_row["COLNAME"].strip())
                col_row = ibm_db.fetch_assoc(col_stmt)

            # Separate system columns, after-image cols, and before-image cols
            system_cols = {"IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION"}
            data_cols = []
            before_cols = []
            for col in all_cols:
                if col in system_cols:
                    continue
                # X-prefixed columns are before-image
                if col.startswith("X") and col[1:] in [c for c in all_cols if c not in system_cols and not c.startswith("X")]:
                    before_cols.append(col)
                elif not col.startswith("X"):
                    data_cols.append(col)
                else:
                    # Column starts with X but no matching non-X column -- treat as data
                    data_cols.append(col)

            topic = f"{self._topic_prefix}.{source_schema}.{source_table}"

            cdt = CDTable(
                source_schema=source_schema,
                source_table=source_table,
                cd_schema=cd_schema,
                cd_table=cd_table,
                data_columns=data_cols,
                before_columns=before_cols,
                topic=topic,
            )
            self._cd_tables.append(cdt)

            logger.info(
                "Discovered CD table %s.%s -> %s (%d data cols, %d before cols)",
                cd_schema, cd_table, topic, len(data_cols), len(before_cols),
            )

        if not self._cd_tables:
            logger.error("No CD tables found in %s.IBMSNAP_REGISTER for configured tables", self._control_schema)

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
                stmt = ibm_db.exec_immediate(self._conn, sql)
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

    def _poll_cd_table(self, cdt: CDTable) -> int:
        """Poll a single CD table for new changes. Returns number of events published."""
        if cdt.last_commitseq is not None:
            # Fetch rows newer than our last position
            sql = (
                f"SELECT * FROM {cdt.cd_schema}.{cdt.cd_table} "
                f"WHERE (IBMSNAP_COMMITSEQ > ? ) "
                f"   OR (IBMSNAP_COMMITSEQ = ? AND IBMSNAP_INTENTSEQ > ?) "
                f"ORDER BY IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ"
            )
            stmt = ibm_db.prepare(self._conn, sql)
            ibm_db.bind_param(stmt, 1, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 2, cdt.last_commitseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.bind_param(stmt, 3, cdt.last_intentseq, ibm_db.SQL_PARAM_INPUT)
            ibm_db.execute(stmt)
        else:
            sql = (
                f"SELECT * FROM {cdt.cd_schema}.{cdt.cd_table} "
                f"ORDER BY IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ"
            )
            stmt = ibm_db.exec_immediate(self._conn, sql)

        count = 0
        row = ibm_db.fetch_assoc(stmt)
        while row:
            event = self._row_to_debezium_event(row, cdt)
            if event:
                self._publish(event, cdt)
                count += 1

            # Update offset
            cdt.last_commitseq = row["IBMSNAP_COMMITSEQ"]
            cdt.last_intentseq = row["IBMSNAP_INTENTSEQ"]

            row = ibm_db.fetch_assoc(stmt)

        return count

    def _row_to_debezium_event(self, row: dict, cdt: CDTable) -> dict | None:
        """Convert a CD table row into a Debezium-format envelope event."""
        raw_op = row.get("IBMSNAP_OPERATION", "").strip()
        op = OP_MAP.get(raw_op)
        if not op:
            logger.warning("Unknown IBMSNAP_OPERATION: %r in %s.%s", raw_op, cdt.cd_schema, cdt.cd_table)
            return None

        # Build after-image (current values)
        after = {}
        for col in cdt.data_columns:
            val = row.get(col)
            after[col] = _serialize(val)

        # Build before-image from X-prefixed columns
        before = {}
        for xcol in cdt.before_columns:
            col = xcol[1:]  # strip X prefix
            val = row.get(xcol)
            before[col] = _serialize(val)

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
        else:  # update
            envelope["before"] = before if before else None
            envelope["after"] = after

        return envelope

    def _publish(self, event: dict, cdt: CDTable):
        """Publish a Debezium-format event to Kafka."""
        try:
            self._producer.produce(
                cdt.topic,
                value=json.dumps(event).encode("utf-8"),
                callback=self._on_delivery,
            )
            self._producer.poll(0)
        except Exception:
            logger.error("Failed to produce to %s", cdt.topic, exc_info=True)
            self._total_errors += 1

    def _on_delivery(self, err, msg):
        if err:
            logger.error("Delivery failed for %s: %s", msg.topic(), err)
            self._total_errors += 1
        else:
            self._total_produced += 1

    def run(self):
        self._running = True
        self._connect_db2()
        self._discover_cd_tables()
        self._init_offsets()

        logger.info(
            "CDC Poller started -- polling %d CD tables every %.1fs",
            len(self._cd_tables), self._poll_interval_s,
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
                        # Reconnect on error
                        try:
                            self._connect_db2()
                        except Exception:
                            logger.error("DB2 reconnect failed", exc_info=True)

                if total > 0:
                    self._producer.flush(timeout=5)
                    logger.info("Published %d CDC events (total=%d)", total, self._total_produced)

                time.sleep(self._poll_interval_s)

        except KeyboardInterrupt:
            logger.info("Interrupted")
        finally:
            self.stop()

    def stop(self):
        self._running = False
        logger.info("Shutting down -- produced=%d errors=%d", self._total_produced, self._total_errors)
        self._producer.flush(timeout=5)
        if self._conn:
            try:
                ibm_db.close(self._conn)
            except Exception:
                pass


def _serialize(val):
    """Make a value JSON-serializable."""
    if val is None:
        return None
    if isinstance(val, bytes):
        return val.hex()
    if isinstance(val, (int, float, str, bool)):
        return val
    return str(val)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    dsn = os.getenv("DB2_DSN", "")
    if not dsn:
        logger.error("DB2_DSN environment variable is required")
        sys.exit(1)

    kafka_bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    topic_prefix = os.getenv("KAFKA_TOPIC_PREFIX", "cdc.csnx")
    control_schema = os.getenv("CDC_CONTROL_SCHEMA", "ASN")
    poll_interval = float(os.getenv("CDC_POLL_INTERVAL_S", "1.0"))

    # Comma-separated list of SCHEMA.TABLE
    tables_str = os.getenv(
        "CDC_SOURCE_TABLES",
        "CSNX.SCWT_ITEM_MOVEMENT,CSNX.SCWT_TASK,CSNX.SCWT_ADJUSTMENT,CSNX.SCWT_ASSIGN_DETAIL,CSNX.SCWT_ASSIGN_HEADER",
    )
    source_tables = [t.strip() for t in tables_str.split(",")]

    poller = CDCPoller(
        db2_dsn=dsn,
        kafka_bootstrap=kafka_bootstrap,
        topic_prefix=topic_prefix,
        source_tables=source_tables,
        control_schema=control_schema,
        poll_interval_s=poll_interval,
    )

    def handle_signal(sig, frame):
        logger.info("Received signal %s", sig)
        poller.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    poller.run()


if __name__ == "__main__":
    main()
