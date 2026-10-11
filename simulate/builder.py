"""Pure transform: a raw export row + its TableMapping -> a business event.

No I/O. The returned event carries a tz-aware datetime in 'timestamp'; it is
serialized to an ISO string by the emitter at publish time.
"""
import os
import uuid

from mapping import TableMapping
from timeshift import parse_ts

SIM_NAMESPACE = uuid.UUID("a3f1c2d4-5e6f-7081-9234-56789abcdef0")

# Stamped on every event, as cdc-service does (ct_csnx/transformer.py).
TENANT_ID = int(os.getenv("TENANT_ID", "1"))


def make_event_id(event_type: str, key_values: list[str]) -> str:
    name = event_type + "|" + "|".join(key_values)
    return str(uuid.uuid5(SIM_NAMESPACE, name))


def passes_filter(expr: str | None, row: dict) -> bool:
    if expr is None:
        return True
    try:
        return bool(eval(expr, {"__builtins__": {}}, dict(row)))  # noqa: S307 - dev tool, restricted globals
    except Exception:
        return False


def build_event(row: dict, tm: TableMapping) -> dict | None:
    if not passes_filter(tm.row_filter, row):
        return None
    ts = parse_ts(row.get(tm.timestamp_column))
    if ts is None:
        return None
    key_values = []
    for k in tm.event_id_keys:
        v = row.get(k)
        key_values.append(str(v) if v is not None else "")
    data = {field_name: row.get(col) for field_name, col in tm.fields.items()}
    return {
        "event_type": tm.event_type,
        "event_id": make_event_id(tm.event_type, key_values),
        "timestamp": ts,
        "source": tm.source,
        "tenant_id": TENANT_ID,
        "company_code": company_code_of(row, data),
        "data": data,
    }


def company_code_of(row: dict, data: dict) -> str:
    """A mapped `company_code` field, else the export's cpy_cd column, else ''."""
    value = data.get("company_code")
    if value is None:
        value = next((v for k, v in row.items() if k.upper() == "CPY_CD"), None)
    return "" if value is None else str(value).strip()
