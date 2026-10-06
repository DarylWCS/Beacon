"""Create cdc replica feeds for CSnx tables from a DB2 catalog extract.

WHY THIS EXISTS

The 114 cdc feeds were built on 14 Sep 2026 from the CLICKS catalog, with exact
DECIMAL(p,s), DB2 nullability and the DB2 primary key. Four FRD tables were missed:
SCWT_ASSIGN_HEADER, SCWT_ASSIGN_DETAIL, SCWT_CAL_EXCEPT and SCWT_AISLE_SUBS. This script builds their feeds the same way,
from the catalog rather than from a CSV header (which would make every column text).

INPUT

A CSV of this DB2 query, run against the CSnx database (DbVisualizer: run, then export
the result grid as CSV with a header row):

    SELECT TABNAME, COLNAME, COLNO, TYPENAME, LENGTH, SCALE, NULLS, KEYSEQ
    FROM SYSCAT.COLUMNS
    WHERE TABSCHEMA = 'CSNX'
      AND TABNAME IN ('SCWT_ASSIGN_HEADER','SCWT_ASSIGN_DETAIL','SCWT_CAL_EXCEPT',
                      'SCWT_AISLE_SUBS')
    ORDER BY TABNAME, COLNO;

USAGE

    python scripts/add_feeds_from_catalog.py catalog.csv            # dry run
    python scripts/add_feeds_from_catalog.py catalog.csv --yes      # create

Connection, ClickHouse target, history and batch settings are copied from an existing
enabled db2 cdc feed (--template, default csnx-scwt_truck), so the new feeds land in the
same database as the rest. Feeds are created enabled, so DB2 capture starts at once --
the rule in CLAUDE.md is to enable first and seed second.

A table that already has an enabled cdc feed is skipped. A table with no primary key in
the catalog is refused unless --pk TABLE=COL1,COL2 is given.

AFTER CREATING: these are ordinary db2 cdc feeds. To load them from the customer CSV
extract instead, run scripts/convert_feeds_to_csv.py on them like the others.
"""

import argparse
import csv
import os
import sys
from collections import defaultdict

import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
TIMEOUT = 30

# DB2 TYPENAME -> (source_type, target_type), matching the strings the 14 Sep feeds use.
# Text of every kind is VARCHAR -> text; numbers keep their exact size.
_TEXT = {"CHARACTER", "CHAR", "VARCHAR", "LONG VARCHAR", "CLOB", "GRAPHIC", "VARGRAPHIC", "DBCLOB"}


def map_type(typename: str, length: int, scale: int) -> tuple[str, str]:
    t = typename.strip().upper()
    if t in _TEXT:
        return "VARCHAR", "text"
    if t == "SMALLINT":
        return "SMALLINT", "integer"
    if t in ("INTEGER", "INT"):
        return "INTEGER", "integer"
    if t == "BIGINT":
        return "BIGINT", "bigint"
    if t in ("DECIMAL", "NUMERIC"):
        return f"DECIMAL({length},{scale})", f"numeric({length},{scale})"
    if t == "DATE":
        return "DATE", "date"
    if t == "TIME":
        return "TIME", "time"
    if t == "TIMESTAMP":
        return "TIMESTAMP", "timestamptz"
    if t in ("DOUBLE", "REAL", "FLOAT", "DECFLOAT"):
        return "DOUBLE", "double precision"
    raise ValueError(f"no mapping for DB2 type {typename!r}")


def read_catalog(path: str) -> dict[str, list[dict]]:
    """Catalog rows grouped by table, in column order. Header names are case-insensitive."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        text = fh.read()
    # DbVisualizer exports tab-separated by default; accept comma and semicolon too.
    header = text.split("\n", 1)[0]
    delimiter = max(("\t", ",", ";"), key=header.count)
    rows = [{k.strip().upper(): (v or "").strip() for k, v in r.items()}
            for r in csv.DictReader(text.splitlines(), delimiter=delimiter)]
    need = {"TABNAME", "COLNAME", "COLNO", "TYPENAME", "LENGTH", "SCALE", "NULLS", "KEYSEQ"}
    if rows and not need <= set(rows[0]):
        raise SystemExit(f"{path}: needs columns {sorted(need)}; has {sorted(rows[0])}")
    tables: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        tables[r["TABNAME"].upper()].append(r)
    for t in tables:
        tables[t].sort(key=lambda r: int(r["COLNO"]))
    return dict(tables)


def build_columns(rows: list[dict], pk_override: list[str] | None) -> tuple[list[dict], list[str]]:
    cols, keyed = [], []
    for i, r in enumerate(rows):
        src_type, tgt_type = map_type(r["TYPENAME"], int(r["LENGTH"] or 0), int(r["SCALE"] or 0))
        keyseq = int(r["KEYSEQ"]) if r["KEYSEQ"] not in ("", "-", "NULL", "(null)") else 0
        cols.append({
            "source_column": r["COLNAME"],
            "source_type": src_type,
            "target_column": r["COLNAME"].lower(),
            "target_type": tgt_type,
            "transform": None,
            "nullable": r["NULLS"].upper() == "Y",
            "is_primary_key": False,
            "ordinal": i,
        })
        if keyseq > 0:
            keyed.append((keyseq, r["COLNAME"]))
    pk = [c.upper() for c in pk_override] if pk_override else [c for _, c in sorted(keyed)]
    names = {c["source_column"] for c in cols}
    unknown = [c for c in pk if c not in names]
    if unknown:
        raise ValueError(f"primary key column(s) not in the table: {unknown}")
    for c in cols:
        if c["source_column"] in pk:
            c["is_primary_key"] = True
            c["nullable"] = False  # the sorting key is non-Nullable by construction
    return cols, [c.lower() for c in pk]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("catalog", help="CSV export of the SYSCAT.COLUMNS query in this file's docstring")
    ap.add_argument("--template", default="csnx-scwt_truck", help="existing db2 cdc feed to copy settings from")
    ap.add_argument("--pk", action="append", default=[], metavar="TABLE=COL1,COL2",
                    help="primary key for a table the catalog gives none for")
    ap.add_argument("--yes", action="store_true", help="create the feeds (default: dry run)")
    args = ap.parse_args()

    overrides = {}
    for spec in args.pk:
        table, _, cols = spec.partition("=")
        overrides[table.strip().upper()] = [c.strip() for c in cols.split(",") if c.strip()]

    tables = read_catalog(args.catalog)
    if not tables:
        print("catalog file has no rows", file=sys.stderr)
        return 2

    r = requests.get(f"{CT_API}/batch-feeds", timeout=TIMEOUT)
    r.raise_for_status()
    existing = r.json()
    tpl = next((f for f in existing if f["name"] == args.template), None)
    if tpl is None or tpl.get("load_mode") != "cdc" or tpl.get("source_type") != "db2":
        print(f"template {args.template!r} is not an existing db2 cdc feed; pass --template", file=sys.stderr)
        return 2

    def source_table(f: dict) -> str:
        cfg = f.get("source_config") or {}
        old = cfg.get("converted_from_db2") or {}
        return str(cfg.get("table") or old.get("table") or "").upper()

    covered = {source_table(f) for f in existing if f.get("load_mode") == "cdc" and f.get("enabled")}
    schema = (tpl.get("source_config") or {}).get("schema", "CSNX")
    taken = {f["name"] for f in existing}

    planned, failed = [], 0
    for table, rows in sorted(tables.items()):
        if table in covered:
            print(f"  skip {table}: already has an enabled cdc feed")
            continue
        try:
            cols, pk = build_columns(rows, overrides.get(table))
        except ValueError as e:
            print(f"  FAILED {table}: {e}", file=sys.stderr)
            failed += 1
            continue
        if not pk:
            print(f"  FAILED {table}: no primary key in the catalog; add --pk {table}=COL1,COL2", file=sys.stderr)
            failed += 1
            continue
        name = f"csnx-{table.lower()}"
        if name in taken:  # e.g. an old disabled full_refresh feed of the same table
            name = f"{table.lower()}_replica"
        if name in taken:
            print(f"  FAILED {table}: feed names {name!r} and csnx-{table.lower()} are both taken", file=sys.stderr)
            failed += 1
            continue
        body = {
            "name": name,
            "description": f"CDC replica of {schema}.{table}, built from the DB2 catalog",
            "source_type": "db2",
            "source_config": {"schema": schema, "table": table},
            "target_type": tpl["target_type"],
            "target_config": tpl.get("target_config") or {},
            "target_schema": tpl["target_schema"],
            "target_table": table.lower(),
            "load_mode": "cdc",
            "primary_key_columns": pk,
            "schedule_cron": None,
            "enabled": True,
            "batch_size": tpl.get("batch_size", 5000),
            "auto_create_target": tpl.get("auto_create_target", True),
            "keep_history": tpl.get("keep_history", True),
            "retention_months": tpl.get("retention_months"),
            "source_connection_id": tpl.get("source_connection_id"),
            "target_connection_id": tpl.get("target_connection_id"),
            "columns": cols,
        }
        types = defaultdict(int)
        for c in cols:
            types[c["source_type"]] += 1
        print(f"  {body['name']:<30} {len(cols):>3} columns  pk={pk}  -> "
              f"{body['target_schema']}.{body['target_table']}  types={dict(types)}")
        planned.append(body)

    if not args.yes:
        print(f"\n{len(planned)} feed(s) planned; nothing created. Re-run with --yes to create.")
        return 1 if failed else 0

    created = 0
    for body in planned:
        try:
            r = requests.post(f"{CT_API}/batch-feeds", json=body, timeout=TIMEOUT)
            r.raise_for_status()
            created += 1
            print(f"  created {body['name']} ({r.json().get('id')})")
        except Exception as e:
            failed += 1
            detail = getattr(getattr(e, "response", None), "text", "")[:300]
            print(f"  FAILED {body['name']}: {e} {detail}", file=sys.stderr)
    print(f"\ndone: {created} created, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
