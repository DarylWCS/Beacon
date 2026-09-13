"""Verify the local postgres container against postgres/seed/manifest.txt.

For every table in the manifest: local row count must equal the Cloud SQL count,
except tables the dump deliberately excluded (listed in the manifest's comment
lines), which are reported as skipped. Also checks that every serial/identity
sequence is at or past the max id of its table, so inserts cannot collide.

Runs psql inside the container; needs no Postgres client on the host.
Exit 0 = clean, 1 = differences.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "postgres" / "seed" / "manifest.txt"

COUNT_SQL = (
    "SELECT n.nspname||'.'||c.relname||'|'||"
    "(xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM '||quote_ident(n.nspname)||'.'||quote_ident(c.relname), false, true, '')))[1]::text "
    "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
    "WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1"
)

# serial/identity columns: table, column, sequence, sequence last_value, table max
SEQ_SQL = """
SELECT t.table_schema||'.'||t.table_name||'|'||t.column_name||'|'||s.seq||'|'||
       COALESCE((xpath('/row/v/text()', query_to_xml('SELECT last_value AS v FROM '||s.seq, false, true, '')))[1]::text,'') ||'|'||
       COALESCE((xpath('/row/m/text()', query_to_xml('SELECT max('||quote_ident(t.column_name)||') AS m FROM '||quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), false, true, '')))[1]::text,'')
FROM information_schema.columns t
JOIN LATERAL (SELECT pg_get_serial_sequence(quote_ident(t.table_schema)||'.'||quote_ident(t.table_name), t.column_name) AS seq) s ON s.seq IS NOT NULL
WHERE t.table_schema NOT IN ('pg_catalog','information_schema')
ORDER BY 1
"""


def psql(db: str, sql: str) -> list[str]:
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "csnx", "-d", db, "-At", "-c", sql],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return [line for line in out.splitlines() if line.strip()]


def main() -> int:
    if not MANIFEST.exists():
        print(f"manifest not found: {MANIFEST}")
        return 1
    expected: dict[tuple[str, str], int] = {}
    excluded_tables: set[str] = set()
    excluded_schemas: set[str] = set()
    for line in MANIFEST.read_text().splitlines():
        if line.startswith("# ct_data excluded tables:"):
            excluded_tables = set(line.split(":", 1)[1].split())
        elif line.startswith("# ct_data excluded schemas:"):
            excluded_schemas = set(line.split(":", 1)[1].split())
        elif line and not line.startswith("#"):
            db, table, count = line.split("|")
            expected[(db, table)] = int(count)

    problems = 0
    for db in ("ct_config", "ct_data"):
        local = {}
        for line in psql(db, COUNT_SQL):
            table, count = line.split("|")
            local[table] = int(count)
        print(f"== {db}: {len(local)} tables locally")
        for (mdb, table), count in sorted(expected.items()):
            if mdb != db:
                continue
            schema = table.split(".")[0]
            if db == "ct_data" and (table in excluded_tables or schema in excluded_schemas):
                status = "skipped (excluded from dump)"
                if table in local:
                    status = "UNEXPECTED: excluded table exists locally"
                    problems += 1
                print(f"   {table:<40} {status}")
                continue
            if table not in local:
                print(f"   {table:<40} MISSING locally (cloud={count})")
                problems += 1
            elif local[table] != count:
                print(f"   {table:<40} MISMATCH local={local[table]} cloud={count}")
                problems += 1
            else:
                print(f"   {table:<40} ok ({count})")
        for table in sorted(set(local) - {t for (d, t) in expected if d == db}):
            print(f"   {table:<40} extra locally (not in manifest) rows={local[table]}")

        for line in psql(db, SEQ_SQL):
            table, col, seq, last, mx = line.split("|")
            if mx and last and int(mx) > int(last):
                print(f"   SEQUENCE {seq} last_value={last} < max({table}.{col})={mx}")
                problems += 1
            else:
                print(f"   sequence {seq} ok (last={last or '-'}, max={mx or '-'})")

    print("\nVERIFY", "PASS" if problems == 0 else f"FAIL ({problems} problem(s))")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
