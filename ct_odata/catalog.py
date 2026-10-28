"""ReportingCatalog: the entity sets ct-odata serves, built from ClickHouse and ct-api.

Once a minute, per exposure database (ct_reporting unless a client's tenant_db says
otherwise), it reads
  system.columns       every kv_ / dv_ / rv_ view's columns and types
  <db>.kv__catalog     measure names and definitions, for descriptions
  system.tables        sorting keys of ct_master.<t>_current: the default rv_ key
and joins them with ct-api's settings (enabled odata_views rows, measure keys). A set
whose key or window column is missing, nullable or unmappable is skipped and reported,
never served half-built: fix the view or its row, not the service (spec "Keys").
A failed refresh keeps the last good catalogue.
"""

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

from auth import DETAIL, DIMENSION, FACT, MEASURES

logger = logging.getLogger(__name__)

SUPPORT_KEYS = {
    "kv__catalog": ["measure_id"],
    "kv__status": ["measure_id"],
    "kv__thresholds": ["metric_id", "tenant_id", "company_code", "warehouse_key", "effective_from"],
    "kv__metrics": ["metric_id"],
}

COLUMNS_SQL = (
    "SELECT table, name, type FROM system.columns "
    "WHERE database = {db:String} "
    "AND (table LIKE 'kv\\\\_%' OR table LIKE 'dv\\\\_%' OR table LIKE 'rv\\\\_%') "
    "ORDER BY table, position")
MEASURE_TEXT_SQL = "SELECT measure_id, display_name, definition FROM {db:Identifier}.kv__catalog"
SORTING_KEYS_SQL = (
    "SELECT name, sorting_key FROM system.tables "
    "WHERE database = 'ct_master' AND name LIKE '%\\\\_current'")

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_DECIMAL = re.compile(r"^Decimal(32|64|128|256)?\((\d+)(?:,\s*(\d+))?\)$")
_DECIMAL_PRECISION = {"32": 9, "64": 18, "128": 38, "256": 76}


# --------------------------------------------------------------------------- types

@dataclass(frozen=True)
class Prop:
    name: str
    ch_type: str               # as ClickHouse reports it
    edm: str                   # Edm.String, Edm.Int64 ...
    nullable: bool
    precision: int | None = None
    scale: int | None = None


def _unwrap(ch_type: str) -> tuple[str, bool]:
    """Strip LowCardinality(...) and Nullable(...) in either order."""
    t, nullable = ch_type.strip(), False
    while True:
        for wrapper in ("LowCardinality(", "Nullable("):
            if t.startswith(wrapper) and t.endswith(")"):
                nullable = nullable or wrapper == "Nullable("
                t = t[len(wrapper):-1].strip()
                break
        else:
            return t, nullable


def map_type(name: str, ch_type: str, group: str) -> Prop | None:
    """The Edm type of a ClickHouse column, or None if it is not exposed (spec table)."""
    t, nullable = _unwrap(ch_type)

    def p(edm, precision=None, scale=None):
        return Prop(name, ch_type, edm, nullable, precision, scale)

    if t == "String" or t.startswith(("FixedString(", "Enum8(", "Enum16(")):
        return p("Edm.String")
    if t in ("Int8", "Int16", "Int32", "UInt8", "UInt16"):
        return p("Edm.Int32")
    if t in ("Int64", "UInt32"):
        return p("Edm.Int64")
    if t == "UInt64":
        # kv_ views already cast to Int64 (Architecture v1.1 9.1); elsewhere 2^64 needs room
        return p("Edm.Int64") if group == MEASURES else p("Edm.Decimal", 20, 0)
    if t in ("Int128", "UInt128", "Int256", "UInt256"):
        return p("Edm.String")
    if t in ("Float32", "Float64"):
        return p("Edm.Double")
    m = _DECIMAL.match(t)
    if m:
        size, a, b = m.groups()
        if size:                                   # Decimal32(S): one argument, the scale
            return p("Edm.Decimal", _DECIMAL_PRECISION[size], int(a))
        return p("Edm.Decimal", int(a), int(b or 0))
    if t == "Bool":
        return p("Edm.Boolean")
    if t in ("Date", "Date32"):
        return p("Edm.Date")
    if t == "DateTime" or t.startswith("DateTime("):
        return p("Edm.DateTimeOffset", 0)
    if t.startswith("DateTime64("):
        digits = re.match(r"DateTime64\((\d+)", t)
        return p("Edm.DateTimeOffset", int(digits.group(1)) if digits else 3)
    if t == "UUID":
        return p("Edm.Guid")
    return None                                    # Array, Map, Tuple, Nested, IPv4/6, JSON ...


# --------------------------------------------------------------------------- sets

@dataclass
class EntitySet:
    name: str
    group: str                         # measures | dimension | fact | detail
    props: list[Prop]
    key: list[str]
    date_column: str | None = None
    description: str = ""
    dropped: list[str] = field(default_factory=list)

    def prop(self, name: str) -> Prop | None:
        return next((p for p in self.props if p.name == name), None)

    @property
    def has_tenant(self) -> bool:
        return self.prop("tenant_id") is not None

    @property
    def windowed(self) -> bool:
        """Read a date window at a time: every fact set, and a detail set with a date
        column. A detail set without one is read whole (reference tables)."""
        return self.group == FACT or (self.group == DETAIL and self.date_column is not None)


@dataclass
class Model:
    db: str
    sets: dict[str, EntitySet]
    skipped: list[dict]
    refreshed_at: datetime


def _group_of(view: str, settings_views: dict) -> str | None:
    if view in SUPPORT_KEYS or view.startswith("kv_"):
        return MEASURES
    row = settings_views.get(view)
    return row["kind"] if row else None


def build_model(db: str, columns: list[tuple], measure_text: dict[str, tuple[str, str]],
                sorting_keys: dict[str, str], settings_views: dict[str, dict],
                measures: dict[str, dict]) -> Model:
    """Pure: the rows read from ClickHouse plus ct-api's settings -> entity sets."""
    by_table: dict[str, list[tuple[str, str]]] = {}
    for table, name, ch_type in columns:
        by_table.setdefault(table, []).append((name, ch_type))

    sets: dict[str, EntitySet] = {}
    skipped: list[dict] = []

    def skip(view, reason):
        skipped.append({"set": view, "reason": reason})

    for view, cols in sorted(by_table.items()):
        group = _group_of(view, settings_views)
        if group is None:
            continue                                   # dv_/rv_ without an enabled row: not exposed
        if group == MEASURES and view not in SUPPORT_KEYS and view not in measures:
            skip(view, "no measure in ct-api defines this kv_ view")
            continue
        if not _IDENT.match(view):
            skip(view, "the view name is not an OData identifier")
            continue

        props, dropped = [], []
        for name, ch_type in cols:
            prop = map_type(name, ch_type, group) if _IDENT.match(name) else None
            (props.append(prop) if prop else dropped.append(f"{name} {ch_type}"))
        if dropped:
            logger.info("%s.%s: columns not exposed: %s", db, view, ", ".join(dropped))

        row = settings_views.get(view, {})
        if view in SUPPORT_KEYS:
            key, description = SUPPORT_KEYS[view], "Measure support view."
        elif group == MEASURES:
            key = measures[view]["key_columns"]
            name, definition = measure_text.get(view[3:], (measures[view].get("display_name", ""), ""))
            description = " — ".join(x for x in (name, definition) if x)
            description += " (bucket is local wall-clock, not UTC.)"
        else:
            key = row.get("key_columns") or [
                c.strip() for c in sorting_keys.get(f"{view[3:]}_current", "").split(",") if c.strip()]
            description = f"{group.capitalize()} view" + (
                f"; filter {row['date_column']} to at most the client's window." if row.get("date_column")
                else "; read whole.")

        es = EntitySet(view, group, props, list(key), row.get("date_column"), description, dropped)
        if not es.key:
            skip(view, "no key: set key_columns on its OData views row")
            continue
        bad = [k for k in es.key if es.prop(k) is None or es.prop(k).nullable]
        if bad:
            skip(view, f"key column(s) missing, nullable or not exposed: {', '.join(bad)}")
            continue
        if es.group == FACT and es.date_column is None:
            skip(view, "a fact view needs a window column")
            continue
        if es.date_column is not None and (es.prop(es.date_column) is None
                                           or es.prop(es.date_column).edm not in ("Edm.Date", "Edm.DateTimeOffset")):
            skip(view, f"window column {es.date_column!r} is missing or not a date")
            continue
        sets[view] = es

    for view, row in settings_views.items():
        if view not in by_table:
            skip(view, "enabled in OData views but not found in ClickHouse")
    return Model(db, sets, skipped, datetime.now(timezone.utc))


class ReportingCatalog:
    def __init__(self, cfg, ch, settings, registry=None):
        self._cfg, self._ch, self._settings, self._registry = cfg, ch, settings, registry
        self._lock = threading.Lock()
        self._models: dict[str, Model] = {}
        self._error: str | None = None

    def databases(self) -> set[str]:
        dbs = {"ct_reporting"}
        for c in (self._registry.all() if self._registry else []):
            if c.get("tenant_db"):
                dbs.add(c["tenant_db"])
        return dbs

    def _read(self, db: str) -> Model:
        columns = self._ch.query(COLUMNS_SQL, {"db": db}).result_rows
        try:
            text = {r[0]: (r[1], r[2]) for r in
                    self._ch.query(MEASURE_TEXT_SQL, {"db": db}).result_rows}
        except Exception:                                  # descriptions are optional
            logger.warning("Could not read %s.kv__catalog for descriptions", db, exc_info=True)
            text = {}
        keys = {r[0]: r[1] for r in self._ch.query(SORTING_KEYS_SQL).result_rows}
        return build_model(db, columns, text, keys, self._settings.views, self._settings.measures)

    def refresh(self) -> None:
        if not self._ch.available or not self._settings.loaded:
            return
        for db in sorted(self.databases()):
            try:
                model = self._read(db)
            except Exception as e:
                self._error = f"{db}: {e.__class__.__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}"
                logger.exception("Catalog refresh failed for %s; keeping the last good one", db)
                continue
            with self._lock:
                self._models[db] = model
            self._error = None
            logger.info("Catalog %s: %d entity sets, %d skipped", db, len(model.sets), len(model.skipped))

    def model(self, db: str) -> Model | None:
        with self._lock:
            return self._models.get(db)

    def health(self) -> dict:
        m = self.model("ct_reporting")
        return {"entity_sets": len(m.sets) if m else 0,
                "last_catalog_refresh": m.refreshed_at.isoformat() if m else None,
                "skipped": m.skipped if m else [],
                "dropped_columns": {s.name: s.dropped for s in m.sets.values() if s.dropped} if m else {},
                "catalog_error": self._error}

    def start(self) -> None:
        self.refresh()

        def loop():
            import time
            while True:
                time.sleep(self._cfg.catalog_refresh_interval_s)
                self.refresh()
        threading.Thread(target=loop, daemon=True, name="odata-catalog").start()
