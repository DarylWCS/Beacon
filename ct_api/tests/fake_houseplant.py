"""A stand-in for the `houseplant` command in tests (tests/test_schema_changes.py).

Behaves like Houseplant 0.2.5 where it matters to app/schema/houseplant.py: the ledger
lives in ledger.json in the working directory (the fake ClickHouse reads the same file),
`migrate:up V` applies only V, `migrate:down` rolls back the latest active version, an
unknown version prints an error and exits 0, and a migration whose SQL contains FAIL
raises (non-zero exit) without being recorded. It prints the password it was given, so a
test can prove the runner scrubs it.
"""
import json
import os
import sys

import yaml

LEDGER = "ledger.json"


def load():
    return json.load(open(LEDGER)) if os.path.exists(LEDGER) else None


def save(rows):
    json.dump(rows, open(LEDGER, "w"))


def files():
    d = os.path.join("ch", "migrations")
    return {f.split("_", 1)[0]: os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".yml")} \
        if os.path.isdir(d) else {}


def main():
    cmd, args = sys.argv[1], sys.argv[2:]
    env = os.environ["HOUSEPLANT_ENV"]
    print(f"connecting as {os.environ['CLICKHOUSE_USER']} / {os.environ['CLICKHOUSE_PASSWORD']}")
    if cmd == "init":
        os.makedirs(os.path.join("ch", "migrations"), exist_ok=True)
        if load() is None:
            save([])
        print("✨ initialised")
        return 0
    rows = load()
    if cmd == "migrate:up":
        version = args[0]
        path = files().get(version)
        if path is None:
            print(f"Migration {version} not found")
            return 0
        doc = yaml.safe_load(open(path))
        sql = doc[env]["up"].format(table=doc["table"])
        if "FAIL" in sql:
            raise SystemExit("clickhouse_driver.errors.ServerException: Code: 62. Syntax error near FAIL")
        rows.append([version, 1])
        save(rows)
        print(f"✓ Applied migration {version}")
        return 0
    if cmd == "migrate:down":
        active = sorted(v for v, a in rows if a)
        if not active:
            print("No migrations to roll back")
            return 0
        rows = [[v, 0 if v == active[-1] else a] for v, a in rows]
        save(rows)
        print(f"✓ Rolled back migration {active[-1]}")
        return 0
    print(f"unknown command {cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
