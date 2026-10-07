"""Reading and sorting snapshot CSVs.

Value conventions here must match ct_batch/sources/csv_source.py, which reads the same
files for the initial seed. Each service is its own Docker build context, so the two are
duplicated rather than shared -- the arrangement this repo already uses for
_to_clickhouse_type across ct_batch and ct_replica_writer. Keep them in step.

Header validation is stricter than the seed path's needs to be. On the seed side
runner._map_row raises on a missing source column; on this side
ct_replica_writer/message.py:map_row uses .get(), so an unvalidated header would turn a
misspelled column into a silent NULL for the whole load.

External sort: snapshots are too large to sort in memory, so the file is read in runs of
SORT_CHUNK_ROWS, each run written to a temporary file, and the runs merged with
heapq.merge. Peak memory is one run, not one table.
"""

import csv
import errno
import glob
import gzip
import heapq
import io
import json
import logging
import os
import shutil
from typing import Iterable, Iterator

from diff import key_of

logger = logging.getLogger(__name__)

DEFAULT_ENCODING = "utf-8-sig"
DEFAULT_DELIMITER = ","
SORT_CHUNK_ROWS = 200_000

# Matches ct_batch/sources/csv_source.py: a wide CSnx row with a CLOB column exceeds the
# stdlib default of 128 KiB per field.
csv.field_size_limit(16 * 1024 * 1024)


class CSVReadError(ValueError):
    """A file that cannot be trusted as a complete snapshot. Always an operator error,
    so the message says what to fix in the drop rather than in the code."""


def resolve_path(root: str, file_name: str) -> str:
    """Absolute path of `file_name` inside `root`, refusing anything that escapes it."""
    if not root:
        raise CSVReadError("csv connection has no `root`; set the drop folder on the connection")
    if not file_name:
        raise CSVReadError("csv feed has no `file` in source_config")
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, file_name))
    if full != base and not full.startswith(base + os.sep):
        raise CSVReadError(f"csv file {file_name!r} resolves outside the connection root")
    return full


def resolve_snapshot(root: str, pattern: str, must_exist: bool = True) -> str:
    """The snapshot this feed should read now.

    `pattern` is either a literal name (the customer overwrites one file) or a glob
    (SCWT_TASK_*.csv -- dated drops accumulate in the folder). For a glob the newest
    drop wins, chosen by name rather than mtime: both YYYY-MM-DD and YYYYMMDD sort
    correctly as text, and a re-copied older file must not be able to look newest.

    A glob is what makes business_date_from='filename' usable, so it is the normal case.
    """
    full = resolve_path(root, pattern)
    if not any(ch in pattern for ch in "*?["):
        if must_exist and not os.path.exists(full):
            raise CSVReadError(f"{full}: no such file")
        return full

    matches = sorted(p for p in glob.glob(full) if os.path.isfile(p))
    if not matches:
        if must_exist:
            raise CSVReadError(f"no file matches {pattern!r} in {root}")
        return full
    return matches[-1]


def open_text(path: str, encoding: str):
    """Open a snapshot, transparently un-gzipping a .gz file.

    newline="" is required by the csv module: it must see raw line endings so a quoted
    field containing CR/LF is not split.
    """
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding=encoding, newline="")
    return open(path, "r", encoding=encoding, newline="")


def validate_header(header: list[str] | None, required: Iterable[str], path: str) -> list[str]:
    """Check the header carries every column the feed maps. Returns the unmapped extras.

    A missing column is a failed run rather than a column of nulls: this feed is the
    source of truth for its table, so nulling a column would not merely lose data, it
    would overwrite good data in <t>_current with nothing.
    """
    required = list(required)
    if not header:
        raise CSVReadError(f"{path}: file is empty (no header row)")
    present = set(header)
    missing = [c for c in required if c not in present]
    if missing:
        shown = ", ".join(sorted(missing)[:10])
        raise CSVReadError(
            f"{path}: header is missing {len(missing)} mapped column(s): {shown}"
            + (" ..." if len(missing) > 10 else "")
            + ". Column names are case-sensitive, and this feed's come from the DB2 "
            "catalog (upper case)."
        )
    return [h for h in header if h not in set(required)]


def coerce_row(row: dict, null_token: str) -> dict:
    """Apply the CSV null convention.

    Everything else stays a string. The replica writers insert as JSONEachRow with
    date_time_input_format=best_effort, so ClickHouse parses each value against the
    target column's type -- and DB2 decimals already travel as strings today
    (ct_csnx/poll.py:serialize). The one thing that path cannot do is turn "" into NULL;
    an empty cell into a Nullable(Int32) fails the insert.
    """
    return {k: (None if v == null_token else v) for k, v in row.items()}


def read_rows(
    path: str,
    columns: Iterable[str],
    delimiter: str = DEFAULT_DELIMITER,
    encoding: str = DEFAULT_ENCODING,
    null_token: str = "",
) -> Iterator[dict]:
    """Stream a snapshot as dicts holding exactly `columns`, in `columns` order.

    Projecting to the feed's column list here (rather than carrying the file's own
    shape) is what lets the diff compare a baseline written yesterday against a file
    read today: an unmapped column added to the extract cannot make every row look
    changed.
    """
    columns = list(columns)
    with open_text(path, encoding) as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        extras = validate_header(reader.fieldnames, columns, path)
        if extras:
            logger.info("%s: ignoring %d unmapped column(s): %s", path, len(extras), ", ".join(extras[:10]))
        for lineno, raw in enumerate(reader, start=2):
            # DictReader files surplus fields under the None key and pads a short row
            # with None. Either way the file disagrees with its own header, and a
            # partially-read snapshot would look like a pile of deletes tomorrow.
            if None in raw or any(v is None for v in raw.values()):
                raise CSVReadError(
                    f"{path}: line {lineno} has a different number of fields than the header"
                )
            row = coerce_row(raw, null_token)
            yield {c: row[c] for c in columns}


def _write_run(rows: list[dict], tmpdir: str, index: int) -> str:
    """Spill one sorted run to disk as JSON lines.

    JSON rather than CSV: it round-trips None as null, where CSV would turn it back into
    "" and quietly undo the null coercion before the diff ever sees it.
    """
    path = os.path.join(tmpdir, f"run-{index:05d}.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    return path


def _read_run(path: str) -> Iterator[dict]:
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line)


def sorted_rows(
    rows: Iterable[dict],
    pk_columns: Iterable[str],
    tmpdir: str,
    chunk_rows: int = SORT_CHUNK_ROWS,
) -> Iterator[dict]:
    """Sort `rows` by primary key using bounded memory.

    Sorts with diff.key_of so the ordering is exactly the one the merge-join expects --
    if the two ever disagreed the diff would report nonsense deletes, so they share the
    function rather than each having their own idea of a key.

    `tmpdir` must outlive the returned iterator; the caller owns it (a
    TemporaryDirectory context) so the spill files are cleaned up even if the run fails.
    """
    pk_columns = list(pk_columns)
    runs: list[str] = []
    buf: list[dict] = []

    for row in rows:
        buf.append(row)
        if len(buf) >= chunk_rows:
            buf.sort(key=lambda r: key_of(r, pk_columns))
            runs.append(_write_run(buf, tmpdir, len(runs)))
            buf = []

    # The common case for a small table: everything fits in one run, so nothing is
    # ever written to disk.
    if not runs:
        buf.sort(key=lambda r: key_of(r, pk_columns))
        yield from buf
        return

    if buf:
        buf.sort(key=lambda r: key_of(r, pk_columns))
        runs.append(_write_run(buf, tmpdir, len(runs)))

    logger.info("External sort: merging %d run(s) of up to %d rows", len(runs), chunk_rows)
    yield from heapq.merge(*(_read_run(p) for p in runs), key=lambda r: key_of(r, pk_columns))


def sorted_snapshot(
    path: str,
    columns: Iterable[str],
    pk_columns: Iterable[str],
    tmpdir: str,
    delimiter: str = DEFAULT_DELIMITER,
    encoding: str = DEFAULT_ENCODING,
    null_token: str = "",
    chunk_rows: int = SORT_CHUNK_ROWS,
) -> Iterator[dict]:
    """read_rows + sorted_rows: a snapshot file as a key-ordered stream of dicts."""
    return sorted_rows(
        read_rows(path, columns, delimiter, encoding, null_token),
        pk_columns,
        tmpdir,
        chunk_rows,
    )


def stage_snapshot(rows: Iterable[dict], path: str) -> int:
    """Write today's snapshot -- already sorted and projected -- to the staging path.

    This file serves twice: it is the "today" side of the diff (read back from disk, so
    the sort runs only once), and once the publish succeeds it *becomes* tomorrow's
    baseline by rename. It is deliberately not promoted here; see promote_baseline.

    JSON lines for the same reason the sort runs use it: it round-trips None as null,
    where CSV would turn it back into "" and quietly undo the null coercion.
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
            count += 1
    return count


def promote_baseline(staging: str, baseline: str) -> None:
    """Make the staged snapshot the new baseline. The last step of a successful run.

    os.replace is atomic on both POSIX and Windows, so a crash here leaves either
    yesterday's baseline or today's, never a truncated file -- which matters more than
    it looks: a half-written baseline would read as a mass delete on the next run.

    Ordering is the point. The baseline advances only after every change has been
    acknowledged by Redis, the same way the CDC poller advances its offset only after
    publishing (ct_csnx/service.py:_poll_cd_table). A crash before this line re-diffs
    the same day and re-publishes -- at-least-once, never lost.

    Staging lives in the container-local work dir and the baseline in the bind-mounted
    state dir, so the rename can cross file systems, which os.replace refuses (EXDEV).
    Then: copy to <baseline>.tmp beside the baseline, fsync, and os.replace that -- the
    final step is still an atomic rename on the baseline's own file system. copyfile, not
    copy2: the new baseline must get a fresh mtime, because _needs_run compares it with
    the drop's, and a copied older mtime would reprocess the same drop for ever.
    """
    try:
        os.replace(staging, baseline)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    tmp = baseline + ".tmp"
    try:
        shutil.copyfile(staging, tmp)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, baseline)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise
    os.remove(staging)


def read_baseline(path: str) -> Iterator[dict]:
    """Yesterday's snapshot, in the order write_baseline left it."""
    if not os.path.exists(path):
        raise CSVReadError(
            f"no baseline at {path}: this table has not been seeded yet. Seed it from a "
            f"snapshot first (Seed Now on the feed), which also writes the first baseline."
        )
    return _read_run(path)
