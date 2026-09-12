"""Pure helpers for the CD-table poll loop. No I/O, so they are unit-testable on the host."""

OP_MAP = {"I": "c", "U": "u", "D": "d"}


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
        "captured_at": captured_at_iso,
        "row": image,
    }
