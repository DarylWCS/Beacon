"""Discovers ASN change-data (CD) tables and keeps the active poll set in sync with config.

The set of source tables to poll is the union of what the CDC mappings reference,
what the cdc batch feeds reference, and the legacy CDC_SOURCE_TABLES env var. Tables
are discovered one at a time from IBMSNAP_REGISTER so a new feed can be picked up on
a reconcile without restarting the service.
"""

import logging
from dataclasses import dataclass

import ibm_db

from offsets import OffsetStore

logger = logging.getLogger(__name__)

SYSTEM_COLUMNS = {"IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION"}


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

    @property
    def key(self) -> tuple[str, str]:
        return (self.source_schema, self.source_table)


def split_columns(all_cols: list[str]) -> tuple[list[str], list[str]]:
    """Separate after-image data columns from X-prefixed before-image columns.

    A column is a before-image only if its name minus the leading X is itself a
    (non-system) column of the table; a data column that merely starts with X stays
    a data column.
    """
    plain = {c for c in all_cols if c not in SYSTEM_COLUMNS and not c.startswith("X")}
    data_cols: list[str] = []
    before_cols: list[str] = []
    for col in all_cols:
        if col in SYSTEM_COLUMNS:
            continue
        if col.startswith("X") and col[1:] in plain:
            before_cols.append(col)
        else:
            data_cols.append(col)
    return data_cols, before_cols


def _fetch_all(stmt) -> list[dict]:
    rows = []
    row = ibm_db.fetch_assoc(stmt)
    while row:
        rows.append(row)
        row = ibm_db.fetch_assoc(stmt)
    return rows


class CDTableRegistry:
    def __init__(self, control_schema: str):
        self._control_schema = control_schema
        self._tables: dict[tuple[str, str], CDTable] = {}

    def active(self) -> list[CDTable]:
        return list(self._tables.values())

    def get(self, source_schema: str, source_table: str) -> CDTable | None:
        return self._tables.get((source_schema.upper(), source_table.upper()))

    # -- discovery ---

    def discover(self, conn, source_schema: str, source_table: str) -> CDTable | None:
        """Look up one table's CD table in IBMSNAP_REGISTER and introspect its columns."""
        sql = (
            f"SELECT SOURCE_OWNER, SOURCE_TABLE, CD_OWNER, CD_TABLE "
            f"FROM {self._control_schema}.IBMSNAP_REGISTER "
            f"WHERE SOURCE_OWNER = ? AND SOURCE_TABLE = ?"
        )
        stmt = ibm_db.prepare(conn, sql)
        ibm_db.bind_param(stmt, 1, source_schema, ibm_db.SQL_PARAM_INPUT)
        ibm_db.bind_param(stmt, 2, source_table, ibm_db.SQL_PARAM_INPUT)
        ibm_db.execute(stmt)
        regs = _fetch_all(stmt)
        if not regs:
            logger.error(
                "%s.%s is not registered in %s.IBMSNAP_REGISTER -- register it (docs/db2-cdc-setup.md)",
                source_schema, source_table, self._control_schema,
            )
            return None

        reg = regs[0]
        cd_schema = reg["CD_OWNER"].strip()
        cd_table = reg["CD_TABLE"].strip()

        col_stmt = ibm_db.prepare(
            conn,
            "SELECT COLNAME FROM SYSCAT.COLUMNS WHERE TABSCHEMA = ? AND TABNAME = ? ORDER BY COLNO",
        )
        ibm_db.bind_param(col_stmt, 1, cd_schema, ibm_db.SQL_PARAM_INPUT)
        ibm_db.bind_param(col_stmt, 2, cd_table, ibm_db.SQL_PARAM_INPUT)
        ibm_db.execute(col_stmt)
        all_cols = [r["COLNAME"].strip() for r in _fetch_all(col_stmt)]
        data_cols, before_cols = split_columns(all_cols)

        cdt = CDTable(
            source_schema=reg["SOURCE_OWNER"].strip(),
            source_table=reg["SOURCE_TABLE"].strip(),
            cd_schema=cd_schema,
            cd_table=cd_table,
            data_columns=data_cols,
            before_columns=before_cols,
        )
        logger.info(
            "Discovered CD table %s.%s -> %s.%s (%d data cols, %d before cols)",
            cd_schema, cd_table, cdt.source_schema, cdt.source_table, len(data_cols), len(before_cols),
        )
        return cdt

    def _init_offset(self, conn, cdt: CDTable, offset_store: OffsetStore) -> None:
        """Stored offset wins; otherwise start from the newest CD row so we only see new changes."""
        stored = offset_store.get(cdt.cd_schema, cdt.cd_table)
        if stored is not None:
            cdt.last_commitseq, cdt.last_intentseq = stored
            logger.info(
                "Resumed offset for %s.%s: commitseq=%s",
                cdt.cd_schema, cdt.cd_table, cdt.last_commitseq.hex(),
            )
            return

        sql = (
            f"SELECT IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ FROM {cdt.cd_schema}.{cdt.cd_table} "
            f"ORDER BY IBMSNAP_COMMITSEQ DESC, IBMSNAP_INTENTSEQ DESC FETCH FIRST 1 ROW ONLY"
        )
        stmt = ibm_db.exec_immediate(conn, sql)
        row = ibm_db.fetch_assoc(stmt)
        if row:
            cdt.last_commitseq = row["IBMSNAP_COMMITSEQ"]
            cdt.last_intentseq = row["IBMSNAP_INTENTSEQ"]
            # Persist the starting point too. The poll loop only stores an offset after
            # it publishes rows, so a table that stays quiet after discovery would
            # otherwise re-initialise at *restart-time* max and skip any change that
            # landed while the service was down.
            offset_store.set(cdt.cd_schema, cdt.cd_table, cdt.last_commitseq, cdt.last_intentseq)
            logger.info(
                "Initialized offset for %s.%s at current max commitseq=%s",
                cdt.cd_schema, cdt.cd_table, cdt.last_commitseq.hex(),
            )
        else:
            logger.info("No rows yet in %s.%s -- will capture all new changes", cdt.cd_schema, cdt.cd_table)

    # -- reconcile ---

    def reconcile(
        self, conn, wanted: set[tuple[str, str]], offset_store: OffsetStore
    ) -> tuple[list[CDTable], list[tuple[str, str]]]:
        """Bring the active set in line with `wanted`. Returns (added, removed)."""
        wanted = {(s.upper(), t.upper()) for s, t in wanted}
        added: list[CDTable] = []
        for key in sorted(wanted - self._tables.keys()):
            try:
                cdt = self.discover(conn, *key)
            except Exception:
                logger.exception("Discovery failed for %s.%s; will retry on next reconcile", *key)
                continue
            if cdt is None:
                continue
            try:
                self._init_offset(conn, cdt, offset_store)
            except Exception:
                logger.exception("Offset init failed for %s.%s; will retry on next reconcile", *key)
                continue
            self._tables[key] = cdt
            added.append(cdt)

        removed = sorted(self._tables.keys() - wanted)
        for key in removed:
            del self._tables[key]
            logger.info("Stopped polling %s.%s (no mapping or cdc feed wants it; offset kept)", *key)

        return added, removed
