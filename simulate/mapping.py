"""Load and validate the simulator's YAML mapping config."""
from dataclasses import dataclass, field

import yaml

_REQUIRED = ("name", "file", "event_type", "source", "timestamp_column", "event_id_keys", "fields")


@dataclass
class TableMapping:
    name: str
    file: str
    event_type: str
    source: str
    timestamp_column: str
    event_id_keys: list[str]
    fields: dict[str, str]
    row_filter: str | None = None


@dataclass
class SimMapping:
    tables: list[TableMapping] = field(default_factory=list)


def _parse_table(raw: dict, idx: int) -> TableMapping:
    for key in _REQUIRED:
        if key not in raw or raw[key] in (None, "", [], {}):
            raise ValueError(f"tables[{idx}]: missing or empty required key '{key}'")
    if not isinstance(raw["event_id_keys"], list) or not raw["event_id_keys"]:
        raise ValueError(f"tables[{idx}]: 'event_id_keys' must be a non-empty list")
    if not isinstance(raw["fields"], dict):
        raise ValueError(f"tables[{idx}]: 'fields' must be a mapping")
    return TableMapping(
        name=str(raw["name"]),
        file=str(raw["file"]),
        event_type=str(raw["event_type"]),
        source=str(raw["source"]),
        timestamp_column=str(raw["timestamp_column"]),
        event_id_keys=[str(k) for k in raw["event_id_keys"]],
        fields={str(k): str(v) for k, v in raw["fields"].items()},
        row_filter=(str(raw["row_filter"]) if raw.get("row_filter") else None),
    )


def load_mapping(path: str) -> SimMapping:
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    tables = doc.get("tables")
    if not tables or not isinstance(tables, list):
        raise ValueError("mapping must contain a non-empty 'tables' list")
    return SimMapping(tables=[_parse_table(t, i) for i, t in enumerate(tables)])
