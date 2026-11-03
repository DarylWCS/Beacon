"""CSV source -- reads a delimited snapshot file from a mounted drop folder.

Used for the *initial load* of a csv-backed cdc feed: the runner streams the file
through the normal column mapping into ClickHouseSink's cdc seed body, which lands the
rows in <t>_current at version 0 and <t>_raw as op 'R'. Redis is not involved, which is
the point -- a full snapshot of every table would overrun ct.replica's MAXLEN.

Subsequent daily loads are diffs published to ct.replica by ct_csv_feed. That service is
its own Docker build context and carries its own copy of these value conventions; keep
the two in step (the same arrangement as _to_clickhouse_type in ct_batch and
ct_replica_writer).

A header that does not carry a mapped column needs no check here: runner._map_row
already raises, naming the feed and the column.

source_config shape:
    {
        "file":       "SCWT_TASK_*.csv", # relative to the connection's `root`;
                                         # a glob takes the newest matching drop
        "delimiter":  ",",               # optional
        "encoding":   "utf-8-sig",       # optional; default absorbs a BOM
        "null_token": ""                 # optional; cell value meaning SQL NULL
    }

See docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md.
"""

import csv
import glob
import gzip
import io
import logging
import os
from typing import Iterator

logger = logging.getLogger(__name__)

DEFAULT_ENCODING = "utf-8-sig"
DEFAULT_DELIMITER = ","

# A snapshot row can be wide (SCWT_TASK is ~90 columns) and DB2 CLOB columns land in the
# extract in full. The stdlib default of 128 KiB per field is not enough for those.
csv.field_size_limit(16 * 1024 * 1024)


class CSVConfigError(ValueError):
    """Bad file spec, or a file that does not agree with its own header -- an operator
    error, reported with enough detail to fix the drop rather than the code."""


def resolve_path(root: str, file_name: str) -> str:
    """Absolute path of `file_name` inside `root`, refusing anything that escapes it."""
    if not root:
        raise CSVConfigError("csv connection has no `root`; set the drop folder on the connection")
    if not file_name:
        raise CSVConfigError("csv feed has no `file` in source_config")
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, file_name))
    if full != base and not full.startswith(base + os.sep):
        raise CSVConfigError(f"csv file {file_name!r} resolves outside the connection root")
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
            raise CSVConfigError(f"{full}: no such file")
        return full

    matches = sorted(p for p in glob.glob(full) if os.path.isfile(p))
    if not matches:
        if must_exist:
            raise CSVConfigError(f"no file matches {pattern!r} in {root}")
        return full
    return matches[-1]


def open_text(path: str, encoding: str):
    """Open a snapshot for reading, transparently un-gzipping a .gz file.

    newline="" is required by the csv module: it must see the raw line endings so a
    quoted field containing CR/LF is not split.
    """
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding=encoding, newline="")
    return open(path, "r", encoding=encoding, newline="")


def coerce_row(row: dict, null_token: str) -> dict:
    """Apply the CSV null convention.

    Everything else stays a string: the ClickHouse sink's coercers and the JSONEachRow
    path on the delta side both parse from the target column's type, and DB2 decimals
    already travel as strings today (ct_csnx/poll.py:serialize). The one thing neither
    can do is turn "" into NULL -- an empty cell into a Nullable(Int32) fails the insert.
    """
    return {k: (None if v == null_token else v) for k, v in row.items()}


def trim_row(row: dict) -> dict:
    """Right-trim CHAR padding from every text value (source_config.trim_char)."""
    return {k: v.rstrip(" ") if isinstance(v, str) else v for k, v in row.items()}


class CSVSource:
    def __init__(self, config) -> None:
        self._config = config
        self._root = getattr(config, "csv_root", "") or os.getenv("CSV_ROOT", "")

    def open(self) -> None:
        if not self._root:
            raise CSVConfigError("csv source has no root directory (connection `root` or CSV_ROOT)")
        if not os.path.isdir(self._root):
            raise CSVConfigError(f"csv root {self._root!r} is not a directory")

    def close(self) -> None:
        pass

    # -- helpers shared by discover and fetch ---

    @staticmethod
    def _dialect(source_config: dict) -> tuple[str, str, str]:
        return (
            source_config.get("delimiter") or DEFAULT_DELIMITER,
            source_config.get("encoding") or DEFAULT_ENCODING,
            source_config.get("null_token", ""),
        )

    def _path(self, source_config: dict) -> str:
        return resolve_snapshot(self._root, source_config.get("file", ""))

    def discover_columns(self, source_config: dict) -> list[dict]:
        """Header row as a column list, every column typed VARCHAR.

        This exists so the UI's introspect button works, not as a way to build a feed. A
        CSV carries no types, and guessing would be worse than useless here: it would
        look authoritative and be wrong about DECIMAL(p,s), which the replica tables
        depend on. A converted feed keeps the types already derived from the DB2 catalog.
        """
        self.open()
        path = self._path(source_config)
        delimiter, encoding, _ = self._dialect(source_config)
        with open_text(path, encoding) as fh:
            header = next(csv.reader(fh, delimiter=delimiter), None)
        if not header:
            raise CSVConfigError(f"{path}: file is empty (no header row)")
        return [{"name": name, "type": "VARCHAR", "nullable": True} for name in header]

    def fetch(
        self,
        source_config: dict,
        watermark_column: str | None,
        watermark_value: str | None,
        batch_size: int,
    ) -> Iterator[list[dict]]:
        """Stream the whole file in batches.

        Watermarks do not apply to a snapshot: a cdc seed reads the file entire, and the
        runner only passes a watermark for load_mode=incremental.
        """
        self.open()
        path = self._path(source_config)
        delimiter, encoding, null_token = self._dialect(source_config)
        # source_config.trim_char: right-trim CHAR padding from every text value, the
        # same way ct-csv-feed does it (audit.trim_row: nulls first, then rstrip " "), so
        # the seed and the daily diff's baseline agree and the first drop is not a
        # change to every padded row.
        trim = bool(source_config.get("trim_char"))

        logger.info("CSV fetch: %s (delimiter=%r encoding=%s trim_char=%s)", path, delimiter, encoding, trim)
        with open_text(path, encoding) as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            if not reader.fieldnames:
                raise CSVConfigError(f"{path}: file is empty (no header row)")
            batch: list[dict] = []
            for lineno, row in enumerate(reader, start=2):
                # DictReader puts surplus fields under the None key and pads a short row
                # with None. Either means the file does not match its own header, and a
                # partially-read snapshot would look like deletes on the next diff.
                if None in row or any(v is None for v in row.values()):
                    raise CSVConfigError(
                        f"{path}: line {lineno} has a different number of fields than the header"
                    )
                row = coerce_row(row, null_token)
                if trim:
                    row = trim_row(row)
                batch.append(row)
                if len(batch) >= batch_size:
                    yield batch
                    batch = []
            if batch:
                yield batch
