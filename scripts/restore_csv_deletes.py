"""Undo deletes that ct-csv-feed published by mistake.

On 4 Oct 2026 the ct-csv-feed container was still running an image built before
missing_rows=keep existed, so rows absent from the day's CSV drop were published as
deletes. In <t>_current (ReplacingMergeTree(_commitseq, is_deleted)) the delete row wins
and FINAL hides the key. Nothing is lost: the last live version of every such row is
still in <t>_current (and <t>_raw) with a lower _commitseq.

This script re-inserts that last live version with a fresh, higher _commitseq and
is_deleted = 0, so FINAL shows the row again, and appends a matching 'I' row to <t>_raw
so the history explains itself.

    python scripts/restore_csv_deletes.py                 # dry run: counts per table
    python scripts/restore_csv_deletes.py --apply         # do it
    python scripts/restore_csv_deletes.py --since 2026-10-04 --only csnx-scwt_task

Only deletes in the CSV commitseq band (>= 2^100) at or after --since are touched.
Uses the same ct-api / ClickHouse settings as rebuild_replica_tables.py.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rebuild_replica_tables import client, feeds, refuse_shared  # noqa: E402

CSV_BAND = "bitShiftLeft(toUInt128(1), 100)"
CURRENT_META = {"_commitseq", "is_deleted", "_commit_ts", "_captured_at"}
RAW_META = {"_op", "_commitseq", "_intentseq", "_commit_ts", "_captured_at", "_ingested_at"}


def q(name: str) -> str:
    return f"`{name}`"


def columns(ch, db: str, table: str) -> list[str]:
    res = ch.query(
        "SELECT name FROM system.columns WHERE database = %(db)s AND table = %(t)s ORDER BY position",
        parameters={"db": db, "t": table},
    )
    return [r[0] for r in res.result_rows]


def sorting_key(ch, db: str, table: str) -> list[str]:
    res = ch.query(
        "SELECT sorting_key FROM system.tables WHERE database = %(db)s AND name = %(t)s",
        parameters={"db": db, "t": table},
    )
    if not res.result_rows:
        return []
    return [c.strip().strip("`") for c in res.result_rows[0][0].split(",") if c.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--since", default="2026-10-04", help="restore deletes committed on/after this date (UTC)")
    ap.add_argument("--only", nargs="+", help="feed names")
    ap.add_argument("--apply", action="store_true", help="write; without it only count")
    ap.add_argument("--shared-ok", action="store_true",
                    help="also touch tables more than one feed writes; a restored row is stamped "
                         "below FINAL_BAND, so a shipped row it restores loses to the next plan load")
    args = ap.parse_args()

    ch = client()
    # ClickHouse Cloud has several replicas; without this a count run straight after an
    # insert can read a replica that has not seen the insert yet.
    ch.set_client_setting("select_sequential_consistency", 1)
    fs = [f for f in feeds() if f.get("source_type") == "csv"]
    if args.only:
        names = set(args.only)
        fs = [f for f in fs if f["name"] in names]
    if not fs:
        print("no csv feeds matched")
        return 1
    if refuse_shared(fs, args.shared_ok, "restore"):
        return 1

    total_found = total_restored = 0
    for f in fs:
        db, t = f["target_schema"], f["target_table"]
        cur, raw = f"{db}.{q(t + '_current')}", f"{db}.{q(t + '_raw')}"
        pk = sorting_key(ch, db, f"{t}_current")
        if not pk:
            print(f"skip {f['name']}: {cur} not found")
            continue
        pk_list = ", ".join(q(c) for c in pk)

        # Keys deleted in the CSV band since --since whose winning row is still that delete.
        deleted_keys = (
            f"SELECT {pk_list} FROM {cur} "
            f"WHERE ({pk_list}) IN (SELECT {pk_list} FROM {raw} WHERE `_op` = 'D' "
            f"  AND `_commitseq` >= {CSV_BAND} AND `_commit_ts` >= toDateTime64(%(since)s, 3)) "
            f"GROUP BY {pk_list} HAVING argMax(`is_deleted`, `_commitseq`) = 1"
        )
        n = ch.query(f"SELECT count() FROM ({deleted_keys})", parameters={"since": args.since}).result_rows[0][0]
        total_found += n
        if n == 0:
            continue
        print(f"{f['name']}: {n} deleted key(s) to restore", end="", flush=True)
        if not args.apply:
            print("  (dry run)")
            continue

        cur_cols = columns(ch, db, f"{t}_current")
        raw_cols = columns(ch, db, f"{t}_raw")
        data_cols = [c for c in cur_cols if c not in CURRENT_META]
        # One commitseq for the whole restore, above every delete it undoes.
        new_seq = f"({CSV_BAND} + toUInt128({int(time.time() * 1_000_000)}))"

        # Last live version of each deleted key.
        last_live = (
            f"SELECT * FROM {cur} WHERE `is_deleted` = 0 AND ({pk_list}) IN ({deleted_keys}) "
            f"ORDER BY `_commitseq` DESC LIMIT 1 BY {pk_list}"
        )
        sel = ", ".join(q(c) for c in data_cols)
        ch.command(
            f"INSERT INTO {cur} ({sel}, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) "
            f"SELECT {sel}, {new_seq}, 0, now64(3), now64(3) FROM ({last_live})",
            parameters={"since": args.since},
        )
        raw_data = [c for c in raw_cols if c not in RAW_META and c in data_cols]
        rsel = ", ".join(q(c) for c in raw_data)
        ch.command(
            f"INSERT INTO {raw} ({rsel}, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) "
            f"SELECT {rsel}, 'I', {new_seq}, 0, now64(3), now64(3) FROM ({last_live})",
            parameters={"since": args.since},
        )
        left = ch.query(f"SELECT count() FROM ({deleted_keys})", parameters={"since": args.since}).result_rows[0][0]
        if left:
            # No live version in _current for these keys. Take the last non-delete row
            # from _raw instead (the seed and every insert/update is there too).
            raw_live = (
                f"SELECT * FROM {raw} WHERE `_op` != 'D' AND ({pk_list}) IN ({deleted_keys}) "
                f"ORDER BY `_commitseq` DESC, `_intentseq` DESC LIMIT 1 BY {pk_list}"
            )
            ch.command(
                f"INSERT INTO {cur} ({sel}, `_commitseq`, `is_deleted`, `_commit_ts`, `_captured_at`) "
                f"SELECT {sel}, {new_seq}, 0, now64(3), now64(3) FROM ({raw_live})",
                parameters={"since": args.since},
            )
            ch.command(
                f"INSERT INTO {raw} ({rsel}, `_op`, `_commitseq`, `_intentseq`, `_commit_ts`, `_captured_at`) "
                f"SELECT {rsel}, 'I', {new_seq}, 0, now64(3), now64(3) FROM ({raw_live})",
                parameters={"since": args.since},
            )
            left = ch.query(f"SELECT count() FROM ({deleted_keys})", parameters={"since": args.since}).result_rows[0][0]
        total_restored += n - left
        print(f"  restored, {left} still deleted")
        if left:
            # Explain: how many rows, live or deleted, does one of the leftover keys have?
            sample = ch.query(
                f"SELECT {pk_list}, countIf(`is_deleted` = 0) AS live_in_current, "
                f"countIf(`is_deleted` = 1) AS deletes_in_current FROM {cur} "
                f"WHERE ({pk_list}) IN ({deleted_keys}) GROUP BY {pk_list} LIMIT 3",
                parameters={"since": args.since},
            )
            for row in sample.result_rows:
                print(f"    e.g. key={row[:-2]} live rows={row[-2]} delete rows={row[-1]}")

    print(f"\n{total_found} deleted key(s) found, {total_restored} restored"
          + ("" if args.apply else " (dry run: nothing written; add --apply)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
