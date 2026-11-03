"""Loads csv-sourced cdc batch feeds from the CT Config API.

A csv feed is an ordinary cdc feed whose source happens to be a file rather than a DB2
CD table -- same target tables, same column mapping, same writers. This service needs
the source side (which file, how to read it) and the key columns; the replica writers
own everything target-side and read it themselves.
"""

import logging
import threading
from dataclasses import dataclass, field

import requests

from audit import AuditSpec, parse_audit_spec

logger = logging.getLogger(__name__)

DEFAULT_ENCODING = "utf-8-sig"
DEFAULT_DELIMITER = ","


@dataclass(frozen=True)
class CsvFeed:
    id: str
    name: str
    source_schema: str          # stamped on the envelope; cosmetic downstream
    source_table: str
    file: str                   # relative to the csv root
    delimiter: str
    encoding: str
    null_token: str
    business_date_from: str     # "filename" | "mtime"
    primary_key_columns: tuple[str, ...]
    # Source column names, in feed order. The writers map these to target columns; this
    # service only has to project the CSV down to them and compare them.
    source_columns: tuple[str, ...] = field(default_factory=tuple)
    # source_config.missing_rows: "keep" (default) leaves a row that a drop no longer
    # contains in ClickHouse -- it was most likely purged from the customer's DB2, and
    # its history is still worth having. "delete" retracts it, the original behaviour.
    keep_missing: bool = True
    # source_config.trim_char: right-trim CHAR padding from every text value.
    trim_char: bool = False
    # source_config.audit: the change source is a CSnx audit file, not the drop diff;
    # `file` (the drop) is then the snapshot that seeds the first load and checks it.
    audit: AuditSpec | None = None
    # source_config.final_state: this feed's rows are the final state of rows another
    # feed on the same target table also writes, so every load goes in FINAL_BAND and
    # outranks that feed's loads whatever order they publish in (sequence.py).
    final_state: bool = False

    @property
    def slug(self) -> str:
        """Filesystem-safe name for this feed's baseline. Keyed on the feed id, not the
        table name, so renaming a feed cannot orphan its baseline and silently turn the
        next run into a full re-insert."""
        return self.id


def parse_feeds(items: list[dict]) -> dict[str, CsvFeed]:
    """Keep the csv-sourced feeds; skip anything unusable, loudly."""
    out: dict[str, CsvFeed] = {}
    for item in items:
        if str(item.get("source_type") or "").lower() != "csv":
            continue
        cfg = item.get("source_config") or {}
        name = item.get("name", item.get("id"))

        file_name = str(cfg.get("file") or "").strip()
        if not file_name:
            logger.warning("csv feed %s has no source_config.file; skipping", name)
            continue

        pk = tuple(item.get("primary_key_columns") or [])
        if not pk:
            logger.warning("csv feed %s has no primary key columns; skipping", name)
            continue

        cols = sorted(item.get("columns") or [], key=lambda c: c.get("ordinal", 0))
        source_columns = tuple(c["source_column"] for c in cols)
        if not source_columns:
            logger.warning("csv feed %s has no columns; skipping", name)
            continue

        # primary_key_columns are *target* names (they are the ClickHouse sorting key).
        # The diff runs on source-named rows, so translate once here rather than at
        # every comparison -- and fail the feed if a key column is not mapped at all,
        # which would otherwise surface as a null-key error on the first row.
        target_to_source = {c["target_column"]: c["source_column"] for c in cols}
        unmapped = [c for c in pk if c not in target_to_source]
        if unmapped:
            logger.warning(
                "csv feed %s: primary key column(s) %s are not mapped to a source column; skipping",
                name, unmapped,
            )
            continue

        try:
            audit = parse_audit_spec(cfg.get("audit"))
        except ValueError as exc:
            logger.warning("csv feed %s: %s; skipping", name, exc)
            continue

        final_state = cfg.get("final_state") is True
        if final_state and audit is not None:
            # An audit feed mints its own versions (audit.py), outside FINAL_BAND, so
            # the setting would silently do nothing.
            logger.warning("csv feed %s: final_state cannot be used with audit; skipping", name)
            continue

        out[item["id"]] = CsvFeed(
            id=item["id"],
            name=name,
            source_schema=str(cfg.get("schema") or "CSV"),
            source_table=str(cfg.get("table") or item.get("target_table") or name),
            file=file_name,
            delimiter=cfg.get("delimiter") or DEFAULT_DELIMITER,
            encoding=cfg.get("encoding") or DEFAULT_ENCODING,
            null_token=cfg.get("null_token", ""),
            business_date_from=str(cfg.get("business_date_from") or "filename").lower(),
            primary_key_columns=tuple(target_to_source[c] for c in pk),
            source_columns=source_columns,
            keep_missing=str(cfg.get("missing_rows") or "keep").lower() != "delete",
            trim_char=bool(cfg.get("trim_char")),
            audit=audit,
            final_state=final_state,
        )
    return out


class FeedLoader:
    def __init__(self, api_url: str, internal_token: str = ""):
        self._api_url = api_url.rstrip("/")
        self._headers = {"X-Internal-Token": internal_token} if internal_token else {}
        self._feeds: dict[str, CsvFeed] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, CsvFeed]:
        resp = requests.get(
            f"{self._api_url}/batch-feeds",
            params={"enabled": "true", "load_mode": "cdc"},
            headers=self._headers,
            timeout=30,
        )
        resp.raise_for_status()
        return parse_feeds(resp.json())

    def feed_names(self) -> dict[str, str]:
        """Every feed's id -> name, whatever its mode or enabled flag: what decides
        whether a ct.csv.status entry still belongs to a feed. Raises on any failure."""
        resp = requests.get(f"{self._api_url}/batch-feeds", headers=self._headers, timeout=30)
        resp.raise_for_status()
        return {str(item["id"]): item["name"] for item in resp.json()}

    def refresh(self) -> bool:
        """True if the fetch succeeded, even if nothing changed."""
        try:
            feeds = self.fetch()
        except Exception:
            logger.exception("Failed to refresh csv feeds from %s", self._api_url)
            return False
        with self._lock:
            self._feeds = feeds
        logger.info("Loaded %d enabled csv feeds", len(feeds))
        return True

    def snapshot(self) -> dict[str, CsvFeed]:
        with self._lock:
            return dict(self._feeds)
