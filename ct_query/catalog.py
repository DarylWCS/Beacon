"""Dataset catalog: auto-derived per-event-type tables + defined SQL datasets.

Auto-derivation mirrors ct_writer/schema.py table naming (slug + _raw/_current)
so the catalog always matches what ct-writer actually created.
"""

import logging
import re
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)

_TYPE_MAP = {"string": "String", "number": "Float64", "boolean": "Bool",
             "date": "DateTime64(3)"}
RESERVED = {"event_id", "timestamp", "source", "data", "ingested_at"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


def ch_type(field_type: str) -> str:
    return _TYPE_MAP.get(field_type, "String")


@dataclass(frozen=True)
class Dataset:
    name: str
    kind: str                     # "raw" | "current" | "defined"
    table: str | None = None      # auto-derived only
    columns: list = field(default_factory=list)   # [(name, ch_type)]
    time_column: str | None = None
    sql_template: str | None = None               # defined only
    params: list = field(default_factory=list)    # defined only
    description: str | None = None


def _field_columns(fields: list[dict]) -> list[tuple[str, str]]:
    return [(slug(f["name"]), ch_type(f["type"]))
            for f in fields if slug(f["name"]) not in RESERVED]


def build_datasets(event_types: list[dict], defined: list[dict]) -> dict[str, "Dataset"]:
    out: dict[str, Dataset] = {}
    for et in event_types:
        s = slug(et["name"])
        cols = _field_columns(et.get("fields", []))
        raw_cols = [("event_id", "String"), ("timestamp", "DateTime64(3)"),
                    ("source", "String")] + cols + [("ingested_at", "DateTime")]
        out[f"{s}_raw"] = Dataset(name=f"{s}_raw", kind="raw", table=f"{s}_raw",
                                  columns=raw_cols, time_column="timestamp",
                                  description=f"Raw events for {et['name']}")
        if et.get("enable_current_table"):
            cur_cols = cols + [("version", "DateTime64(3)")]
            out[f"{s}_current"] = Dataset(
                name=f"{s}_current", kind="current", table=f"{s}_current",
                columns=cur_cols, time_column="version",
                description=f"Current-state rows for {et['name']}")
    for d in defined:
        if not d.get("enabled", True):
            continue
        if d["name"] in out:
            logger.warning("Defined dataset %r collides with an auto-derived table; skipping it",
                           d["name"])
            continue
        out[d["name"]] = Dataset(name=d["name"], kind="defined",
                                 sql_template=d["sql_template"],
                                 params=d.get("params", []),
                                 description=d.get("description"))
    return out


class Catalog:
    def __init__(self, cfg):
        self._cfg = cfg
        self._datasets: dict[str, Dataset] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, Dataset]:
        base = self._cfg.ct_api_url.rstrip("/")
        event_types = requests.get(f"{base}/event-types", timeout=10)
        event_types.raise_for_status()
        defined = requests.get(f"{base}/api-datasets", timeout=10)
        defined.raise_for_status()
        return build_datasets(event_types.json(), defined.json())

    def refresh(self) -> None:
        try:
            ds = self.fetch()
            with self._lock:
                self._datasets = ds
            logger.info("Catalog loaded: %d datasets", len(ds))
        except Exception:
            logger.exception("Failed to refresh catalog; keeping last good set")

    def get(self, name: str) -> Dataset | None:
        with self._lock:
            return self._datasets.get(name)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._datasets)

    def start(self) -> None:
        self.refresh()
        def loop():
            import time
            while True:
                time.sleep(self._cfg.catalog_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="catalog").start()
