#!/usr/bin/env python
"""Evaluation harness for the Beacon assistant.

Three modes:

  --list    print the cases, no I/O
  --check   run every ground-truth `value_sql` against ClickHouse. No model calls, no
            cost. This is what keeps the eval honest: a case whose ground truth has
            silently stopped working would otherwise score the assistant as wrong.
  (run)     run the assistant over each case and score it. Costs real money, so it
            prints an estimate and requires --yes.

Scored dimensions, deliberately separate:

  value_match        did it get the right number
  tables_precision   did it read the right table, and avoid the forbidden sibling

The second is the dominant failure mode at 120+ tables -- the wrong table produces
confident, wrong SQL rather than an error -- so `schema_selection: true` cases are
also reported as their own headline number.

The run mode is wired up in Phase 2 when the agent exists; --list and --check work now.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

try:
    import clickhouse_connect
    import yaml
except ImportError as e:                                    # pragma: no cover
    sys.exit(f"missing dependency: {e}. pip install clickhouse-connect pyyaml")

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVAL = os.path.join(REPO, "ct_api", "tests", "ai", "eval.yaml")


def load_cases() -> list[dict]:
    with open(EVAL, encoding="utf-8") as fh:
        return (yaml.safe_load(fh) or {}).get("cases", [])


def ch_client():
    return clickhouse_connect.get_client(
        host=os.getenv("CH_HOST", "localhost"),
        port=int(os.getenv("CH_PORT", "8123")),
        username=os.getenv("CH_AI_USER", "ct_ai"),
        password=os.getenv("CH_AI_PASSWORD", "ct_ai_local_pw"),
    )


def cmd_list(cases: list[dict]) -> int:
    by_kind: dict[str, int] = {}
    for c in cases:
        kind = c["expect"].get("kind", "answer")
        by_kind[kind] = by_kind.get(kind, 0) + 1
        flag = " [schema]" if c.get("schema_selection") else ""
        print(f"  {c['id']:<32}{flag:<9} {c['question']}")
    print(f"\n{len(cases)} cases: " + ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items())))
    print(f"  schema-selection cases: {sum(1 for c in cases if c.get('schema_selection'))}")
    return 0


def cmd_check(cases: list[dict]) -> int:
    """Run every ground-truth query. A case whose truth no longer runs is a broken case."""
    client = ch_client()
    ok = failed = skipped = 0
    started = time.monotonic()
    for c in cases:
        sql = (c["expect"].get("value_sql") or "").strip()
        if not sql:
            skipped += 1
            continue
        try:
            rows = client.query(sql).result_rows
            value = rows[0][0] if rows and rows[0] else None
            print(f"  ok    {c['id']:<32} = {value}")
            ok += 1
        except Exception as e:
            print(f"  FAIL  {c['id']:<32} {str(e).splitlines()[0][:90]}")
            failed += 1

    print(f"\nground truth: {ok} ok, {failed} failed, {skipped} with no value_sql "
          f"({time.monotonic() - started:.1f}s)")
    if failed:
        print("  a failing ground-truth query means the CASE is broken, not the assistant")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="print the cases and exit")
    ap.add_argument("--check", action="store_true",
                    help="run the ground-truth SQL only; no model calls, no cost")
    ap.add_argument("--case", help="limit to one case id")
    ap.add_argument("--yes", action="store_true", help="confirm a real (paid) run")
    args = ap.parse_args()

    cases = load_cases()
    if args.case:
        cases = [c for c in cases if c["id"] == args.case]
        if not cases:
            return print(f"no case with id {args.case!r}") or 1

    if args.list:
        return cmd_list(cases)
    if args.check:
        return cmd_check(cases)

    print("The scoring run needs the agent from Phase 2 (Task 13) and is not wired up yet.\n"
          "Use --check to validate ground truth, or --list to see the cases.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
