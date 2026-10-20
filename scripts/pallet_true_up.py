"""True up the two audit-sourced pallet feeds against a full SCWT_PALLET* snapshot.

The audit tables miss customer pallets built at picking and despatched (no audit row
for either), and a pull can leave a gap before the next one. A full snapshot of every
facility, extracted straight after an audit pull, corrects both: ct_csv_feed/trueup.py
has the rules (spec D16, docs/superpowers/specs/2026-10-17-pallet-end-of-day-snapshots-design.md).

    python scripts/pallet_true_up.py plan  [--at ISO-UTC]   # counts and examples, nothing sent
    python scripts/pallet_true_up.py apply [--at ISO-UTC]   # publish the corrections to ct.replica

Run it after ct-csv-feed has loaded the pull and the replica writers have caught up,
then refill the end-of-day days the corrections touch (section 4 of
clickhouse/snapshots/pallet_eod.sql). `plan` again afterwards should find nothing.

`--at` is the snapshot's extract time; by default a second after the latest
MAINT_DATE/MAINT_TIME in either file (the extract cannot be older than what it holds).
The snapshot must be complete -- every facility, no row limit -- or every pallet it
leaves out is deleted: the routine SCWT_PALLET* drop (`where facl = '1' ... fetch first
200000 rows only`) is not. Despatch times come from ct_master.v_scwt_shipped_pallet.

ClickHouse is the feeds' target connection, read from ct-api as rebuild_replica_tables.py
does (CT_INTERNAL_TOKEN from .env). Redis is REDIS_URL, default redis://localhost:6379.
"""

import argparse
import collections
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import redis
import requests

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "ct_csv_feed"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit  # noqa: E402
import trueup  # noqa: E402
from feeds import parse_feeds  # noqa: E402
from publisher import Publisher  # noqa: E402
from reader import read_rows  # noqa: E402
from rebuild_replica_tables import CT_API, _internal_token, client  # noqa: E402

PALLET_FEED = "csnx-scwt_pallet"
DETAIL_FEED = "scwt_pallet_detail"
CSV_ROOT = os.getenv("CSV_ROOT", os.path.join(REPO, "data", "csv"))
STATE_DIR = os.getenv("CSV_STATE_DIR", os.path.join(CSV_ROOT, ".state"))
DB = "ct_master"


def load_feeds() -> tuple[dict, dict]:
    """(parsed CsvFeed, raw ct-api item) for the two pallet feeds."""
    r = requests.get(f"{CT_API}/batch-feeds", params={"enabled": "true", "load_mode": "cdc"},
                     headers={"X-Internal-Token": _internal_token()}, timeout=30)
    r.raise_for_status()
    items = {i["name"]: i for i in r.json()}
    parsed = {f.name: f for f in parse_feeds(list(items.values())).values()}
    for name in (PALLET_FEED, DETAIL_FEED):
        if name not in parsed or not parsed[name].audit:
            raise SystemExit(f"{name} is not an enabled audit-sourced csv feed")
    return ({n: parsed[n] for n in (PALLET_FEED, DETAIL_FEED)},
            {n: items[n] for n in (PALLET_FEED, DETAIL_FEED)})


def t0_of(feed) -> datetime:
    with open(os.path.join(STATE_DIR, f"{feed.slug}.audit.json"), encoding="utf-8") as fh:
        return datetime.fromisoformat(json.load(fh)["t0"])


def snapshot(feed) -> dict[tuple, dict]:
    rows = read_rows(os.path.join(CSV_ROOT, feed.file), feed.source_columns, feed.delimiter,
                     feed.encoding, feed.null_token)
    if feed.trim_char:
        rows = (audit.trim_row(r) for r in rows)
    return {audit.key_of(r, feed.primary_key_columns): r for r in rows}


def wire(v):
    """A ClickHouse value as the CSV path sends it: text the writers parse by column type."""
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (date, Decimal)):
        return str(v)
    return v


def utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def replica(ch, feed, item, at: datetime, t0: datetime) -> dict[tuple, trueup.KeyState]:
    """Every key's latest version as of `at`, its T0 seed image and its first change."""
    to_source = {c["target_column"]: c["source_column"] for c in item["columns"]}
    keys = item["primary_key_columns"]
    k = ", ".join(keys)
    vh = f"{DB}.vh_{item['target_table']}"
    params = {"at": at.strftime("%Y-%m-%d %H:%M:%S"), "seed": str(audit.audit_commitseq(t0, 0)),
              "retract": str(audit.audit_commitseq(t0, trueup.RETRACT_ID))}
    cutoff = "_commit_ts <= toDateTime64({at:String}, 3, 'UTC')"

    def rows(sql):
        res = ch.query(sql, parameters=params)
        names = res.column_names
        for r in res.result_rows:
            yield dict(zip(names, r))

    def source_row(r):
        return {to_source[c]: wire(v) for c, v in r.items() if c in to_source}

    def key(row):
        return tuple(str(row[c]) for c in feed.primary_key_columns)

    out: dict[tuple, trueup.KeyState] = {}
    for r in rows(f"SELECT * FROM {vh} WHERE {cutoff} AND ({k}, _commitseq) IN "
                  f"(SELECT {k}, max(_commitseq) FROM {vh} WHERE {cutoff} GROUP BY {k})"):
        row = source_row(r)
        out[key(row)] = trueup.KeyState(
            alive=r["_op"] != "D", last_ts=utc(r["_commit_ts"]), serial=trueup.serial_of(row), row=row)
    for r in rows(f"SELECT * FROM {vh} WHERE _commitseq = toUInt128({{seed:String}})"):
        row = source_row(r)
        st = out.get(key(row))
        if st is not None:
            st.seed_row = row
    for r in rows(f"SELECT {k}, minIf(_commit_ts, _commitseq > toUInt128({{retract:String}})) AS first, "
                  f"countIf(_commitseq = toUInt128({{retract:String}})) > 0 AS retracted FROM {vh} "
                  f"WHERE {cutoff} AND _commitseq != toUInt128({{seed:String}}) GROUP BY {k}"):
        st = out.get(tuple(str(r[c]) for c in keys))
        if st is not None:
            st.retracted = bool(r["retracted"])
            if r["first"] and utc(r["first"]) > t0:
                st.first_change_ts = utc(r["first"])
    return out


def shipped(ch, tz) -> dict[tuple, datetime]:
    """Despatch time per pallet key (CPY_CD, FACL, WHSE, PALLET_SEQ)."""
    res = ch.query(f"SELECT cpy_cd, facl, whse, toString(pallet_seq), maint_date, maint_time "
                   f"FROM {DB}.v_scwt_shipped_pallet")
    out = {}
    for c, f, w, s, d, t in res.result_rows:
        ts = trueup.local_ts(d, t, tz)
        if ts:
            out[(c, f, w, s)] = ts
    return out


def default_at(snaps, tz) -> datetime:
    latest = max(ts for snap in snaps for r in snap.values()
                 if (ts := trueup.local_ts(r.get("MAINT_DATE"), r.get("MAINT_TIME"), tz)))
    return latest + timedelta(seconds=1)


def build(at_arg: str | None):
    feeds, items = load_feeds()
    pf, df = feeds[PALLET_FEED], feeds[DETAIL_FEED]
    tz = ZoneInfo(pf.audit.timezone)
    snaps = {PALLET_FEED: snapshot(pf), DETAIL_FEED: snapshot(df)}
    at = utc(datetime.fromisoformat(at_arg)) if at_arg else default_at(snaps.values(), tz)
    t0 = t0_of(pf)
    if t0_of(df) != t0:
        raise SystemExit("the two feeds have different T0s")
    print(f"T0 {audit.iso_z(t0)}, extract time {audit.iso_z(at)}")
    for name, snap in snaps.items():
        print(f"  {name}: {len(snap):,} rows in {feeds[name].file}, facilities "
              f"{dict(collections.Counter(k[1] for k in snap))}")

    ch = client()
    states = {name: replica(ch, feeds[name], items[name], at, t0) for name in feeds}
    ship = shipped(ch, tz)

    dk = df.primary_key_columns           # CPY_CD, FACL, WHSE, PLD_SEQ, PALLET_SEQ
    pallet_of = lambda key: (key[0], key[1], key[2], key[dk.index("PALLET_SEQ")])  # noqa: E731

    def line_created(row):
        return trueup.local_ts(row.get("CREATE_DATE"), row.get("CREATE_TIME"), tz)

    # A pallet header has no create time: its earliest line's.
    pallet_created: dict[tuple, datetime] = {}
    for rows in (snaps[DETAIL_FEED].items(),
                 ((k, st.seed_row or st.row) for k, st in states[DETAIL_FEED].items())):
        for key, row in rows:
            ts = line_created(row)
            p = pallet_of(key)
            if ts and (p not in pallet_created or ts < pallet_created[p]):
                pallet_created[p] = ts

    maint = lambda row: trueup.local_ts(row.get("MAINT_DATE"), row.get("MAINT_TIME"), tz)  # noqa: E731
    plans = {
        PALLET_FEED: list(trueup.plan(states[PALLET_FEED], snaps[PALLET_FEED], t0=t0, at=at,
                                      created_at=lambda k, r: pallet_created.get(k),
                                      gone_at=lambda k: ship.get(k), maint_at=maint)),
        DETAIL_FEED: list(trueup.plan(states[DETAIL_FEED], snaps[DETAIL_FEED], t0=t0, at=at,
                                      created_at=lambda k, r: line_created(r),
                                      gone_at=lambda k: ship.get(pallet_of(k)), maint_at=maint)),
    }
    for name, cs in plans.items():
        print(f"{name}: {len(cs):,} corrections")
        by = collections.Counter((c.reason, c.op) for c in cs)
        for (reason, op), n in sorted(by.items()):
            days = collections.Counter(c.ts.astimezone(tz).date().isoformat()
                                       for c in cs if c.reason == reason and c.op == op)
            print(f"  {op} {reason}: {n:,}  by day {dict(sorted(days.items()))}")
        gone = [c for c in cs if c.reason == "gone without an audited delete"]
        if gone:
            def key_of(r, pk=feeds[name].primary_key_columns, lines=name == DETAIL_FEED):
                k = tuple(str(r[c]) for c in pk)
                return pallet_of(k) if lines else k
            print(f"  despatch time known for {sum(key_of(c.row) in ship for c in gone):,} of {len(gone):,} deletes")
    return feeds, plans


def publish(feeds, plans) -> None:
    cfg = SimpleNamespace(replica_stream=os.getenv("REPLICA_STREAM", "ct.replica"),
                          replica_stream_maxlen=int(os.getenv("REPLICA_STREAM_MAXLEN", "1000000")),
                          publish_chunk_rows=5000,
                          stream_high_water=int(os.getenv("CSV_STREAM_HIGH_WATER", "500000")),
                          backpressure_poll_s=5.0)
    pub = Publisher(redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379"), decode_responses=True), cfg)
    captured = datetime.now(timezone.utc)
    for name, cs in plans.items():
        f = feeds[name]
        sent = pub.publish(audit.build_message(f.id, f.source_schema, f.source_table, c.op, c.row,
                                               c.commitseq, 0, c.ts, captured) for c in cs)
        print(f"{name}: published {sent:,}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("plan", "apply"))
    ap.add_argument("--at", help="the snapshot's extract time, ISO, UTC unless it says otherwise")
    args = ap.parse_args()
    feeds, plans = build(args.at)
    if args.command == "apply":
        publish(feeds, plans)
    return 0


if __name__ == "__main__":
    sys.exit(main())
