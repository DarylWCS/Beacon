"""Pure helpers for the CD-table poll loop. No I/O, so they are unit-testable on the host."""

from datetime import datetime

OP_MAP = {"I": "c", "U": "u", "D": "d"}

# Alias the poll query gives IBMSNAP_UOW.IBMSNAP_LOGMARKER -- the commit time of the
# transaction the CD row belongs to. In the IBMSNAP_ namespace so it can never collide
# with a registered source column.
COMMIT_TS_COLUMN = "IBMSNAP_COMMIT_TS"


def serialize(val):
    """Make a DB2 value JSON-serializable."""
    if val is None:
        return None
    if isinstance(val, bytes):
        return val.hex()
    if isinstance(val, (int, float, str, bool)):
        return val
    return str(val)


def trim_partial_commit(rows: list[dict], limit: int) -> tuple[list[dict], bytes | None]:
    """Drop a possibly incomplete trailing commit from a bounded fetch.

    `rows` are ordered by (IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ). If fewer than
    `limit` rows came back the result was complete and is returned as is. If exactly
    `limit` came back, the last commit may have been cut off by the limit, so its rows
    are removed and its commitseq returned. The caller re-reads that commit next cycle
    -- or, when the trimmed list is empty (one commit larger than the limit), re-queries
    that single commitseq without a limit.
    """
    if len(rows) < limit:
        return rows, None
    last = rows[-1]["IBMSNAP_COMMITSEQ"]
    kept = [r for r in rows if r["IBMSNAP_COMMITSEQ"] != last]
    return kept, last


def before_image(row: dict, before_columns: list[str]) -> dict:
    return {xcol[1:]: serialize(row.get(xcol)) for xcol in before_columns}


def after_image(row: dict, data_columns: list[str]) -> dict:
    return {col: serialize(row.get(col)) for col in data_columns}


def commit_ts_iso(row: dict, fallback_iso: str) -> str:
    """Commit time of the row's transaction, as a UTC ISO-8601 string.

    IBMSNAP_UOW.IBMSNAP_LOGMARKER is a DB2 TIMESTAMP with no zone; it is written in the
    source server's local time, and CLICKS runs with CURRENT TIMEZONE = 0, so the value
    is already UTC. (Check with `SELECT CURRENT TIMEZONE FROM SYSIBM.SYSDUMMY1` before
    pointing the service at a server in another zone.)

    Capture prunes IBMSNAP_UOW on the same retention as the CD tables, so the join misses
    only rows whose UOW record went early. Those fall back to poll time -- late by however
    long the row sat unread, but never in the future and never NULL.
    """
    value = row.get(COMMIT_TS_COLUMN)
    if value is None:
        return fallback_iso
    if isinstance(value, datetime):
        return value.isoformat(timespec="milliseconds").replace("+00:00", "") + "Z"
    # ibm_db hands back a string for some drivers: 'YYYY-MM-DD HH:MM:SS.ffffff'
    text = str(value).strip().replace(" ", "T")
    if not text:
        return fallback_iso
    return text[:23] + "Z" if len(text) > 23 else text + "Z"


def build_replica_message(
    feed_id: str,
    source_schema: str,
    source_table: str,
    data_columns: list[str],
    before_columns: list[str],
    row: dict,
    op: str,
    captured_at_iso: str,
) -> dict:
    """One ct.replica entry for one CD row.

    The row image is the after-image for I/U. For D it is the before-image when the
    registration keeps one (IMAGE BOTH); otherwise the CD row's own columns, which DB2
    populates with the deleted row's values.
    """
    if op == "D" and before_columns:
        image = before_image(row, before_columns)
    else:
        image = after_image(row, data_columns)
    return {
        "feed_id": feed_id,
        "schema": source_schema,
        "table": source_table,
        "op": op,
        "commitseq": row["IBMSNAP_COMMITSEQ"].hex(),
        "intentseq": row["IBMSNAP_INTENTSEQ"].hex(),
        "commit_ts": commit_ts_iso(row, captured_at_iso),
        "captured_at": captured_at_iso,
        "row": image,
    }
