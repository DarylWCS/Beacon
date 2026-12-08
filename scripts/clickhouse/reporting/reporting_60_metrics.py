"""Step 60: rebuild and check the measure views (ct_reporting.kv_<id>).

The measure views are built by the Config API, as ct_metric_builder, from the measures
defined in the Config UI. This script never generates SQL itself: it asks the API, so
there is one generator (ct_api/app/metrics/ddl.py) and one ClickHouse user.

Run it after step 50 and before step 90. Step 00 can drop ct_reporting, and every kv_
view goes with it; the pre-aggregated data in ct_metric survives, so `apply` brings the
views straight back.

USAGE

    python reporting_60_metrics.py generate      write generated/ct_reporting_measures.sql, change nothing
    python reporting_60_metrics.py apply         rebuild every measure through the API
    python reporting_60_metrics.py check         every live measure has its view, nothing is stale or failing
    python reporting_60_metrics.py reconcile [--days 30]
                                                 each live SUM / COUNT view against its source

`check` is meant to run nightly beside reporting_95_source_check.sql; it exits 1 on any
problem, so a cron job or scheduled agent can alert on the exit code.

Environment: CT_API_URL, CLICKHOUSE_HOST, CLICKHOUSE_PORT, CLICKHOUSE_USER,
CLICKHOUSE_PASSWORD, CLICKHOUSE_SECURE, CT_REPORTING_DB, CT_METRIC_DB. Point the
ClickHouse settings at the server the Config API builds on (its event connection).
"""

import argparse
import datetime as dt
import os
import sys

import clickhouse_connect
import requests

CT_API = os.getenv("CT_API_URL", "http://localhost:8001/api/v1")
CH = dict(
    # Defaults are the ClickHouse Cloud service every cdc feed targets (connection
    # "Clickhouse-Cloud" in the Config API). The Docker container (clickhouse:8123,
    # user ct) is NOT the data server; pointing here at it by mistake produced a
    # ct_reporting layer nobody reads (4 Oct 2026). Override with CLICKHOUSE_* only
    # when you really mean another server. The password has no default on purpose.
    host=os.getenv("CLICKHOUSE_HOST", "eel0w2zdr2.eu-west-2.aws.clickhouse.cloud"),
    port=int(os.getenv("CLICKHOUSE_PORT", "8443")),
    username=os.getenv("CLICKHOUSE_USER", "default"),
    password=os.environ["CLICKHOUSE_PASSWORD"] if "CLICKHOUSE_PASSWORD" in os.environ
        else sys.exit("CLICKHOUSE_PASSWORD is not set. Set it to the Clickhouse-Cloud password before running."),
    secure=os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true",
)
REPORTING_DB = os.getenv("CT_REPORTING_DB", "ct_reporting")
METRIC_DB = os.getenv("CT_METRIC_DB", "ct_metric")
PLAN_DB = os.getenv("CT_PLAN_DB", "ct_plan")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "generated", "ct_reporting_measures.sql")
COLD_MAX_AGE_HOURS = 26     # a split measure's history must have refreshed within a day (Phase 7)


def api(method: str, path: str, **kw):
    r = requests.request(method, f"{CT_API}{path}", timeout=600, **kw)
    r.raise_for_status()
    return r


def measures() -> list[dict]:
    return api("GET", "/accumulators").json()


def cmd_generate(_args) -> int:
    rows = measures()
    parts = [f"-- ct_reporting measure views, generated {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC",
             "-- from the Config API. Review only: apply with `reporting_60_metrics.py apply`, which",
             "-- runs these as ct_metric_builder and records the result on each measure.", "--"]
    for m in rows:
        src = m["source_view"] if m["source_kind"] == "view" else ", ".join(
            s["event_type"] for s in m["event_sources"])
        parts.append(f"--   {m['id']:<30} {m['build_status']:<6} "
                     f"{'pre-aggregated' if m['effective_preaggregate'] else 'view':<14} {src}")
    for m in rows:
        r = requests.get(f"{CT_API}/accumulators/{m['id']}/ddl", timeout=120)
        parts += ["", f"-- ---- {m['id']}"]
        parts.append(r.text.rstrip() if r.ok else f"-- cannot generate: {r.json().get('detail', r.text)}")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    print(f"wrote {OUT} ({len(rows)} measures)")
    return 0


def cmd_apply(_args) -> int:
    out = api("POST", "/accumulators/build").json()
    for mid in out["built"]:
        print(f"  live   {mid}")
    for mid, err in out["errors"].items():
        print(f"  ERROR  {mid}: {err}")
    print(f"{len(out['built'])} built, {len(out['errors'])} failed")
    return 1 if out["errors"] else 0


def metric_sync_problems(ch, views: set) -> list[str]:
    """The three table-backed support views against the update log that fills them. Same
    checks as ct-api's schema-manager smoke test (ct_api/app/schema/smoke.py metric_sync)
    and the invariant metric_sync_orphan_view."""
    backed = {"kv__catalog", "kv__thresholds", "kv__metrics"}
    problems: list[str] = []
    stale = ch.query(
        "SELECT name FROM system.tables WHERE database = %(db)s "
        "AND name IN %(views)s AND position(create_table_query, 'VALUES') > 0",
        parameters={"db": REPORTING_DB, "views": tuple(sorted(backed))}).result_rows
    for (name,) in stale:
        problems.append(f"{REPORTING_DB}.{name}: the definition still holds VALUES; "
                        f"redeploy ct-api or POST /api/v1/accumulators/build")
    if not backed <= views:
        return problems
    try:
        rows = ch.query(f"SELECT sync_version, threshold_rows, metric_rows, catalog_rows "
                        f"FROM {PLAN_DB}.metric_sync_log ORDER BY sync_version DESC LIMIT 1").result_rows
    except Exception as e:  # noqa: BLE001 -- the table is missing on a server not yet upgraded
        return problems + [f"{PLAN_DB}.metric_sync_log cannot be read: {str(e).splitlines()[0][:200]}"]
    if not rows:
        return problems + [f"{PLAN_DB}.metric_sync_log is empty: nothing has been written yet"]
    for view, want in (("kv__thresholds", int(rows[0][1])), ("kv__metrics", int(rows[0][2])),
                       ("kv__catalog", int(rows[0][3]))):
        live = int(ch.query(f"SELECT count() FROM {REPORTING_DB}.{view}").result_rows[0][0])
        if live != want:
            problems.append(f"{REPORTING_DB}.{view} returns {live} rows, not the {want} "
                            f"the last update wrote")
    return problems


def cmd_check(_args) -> int:
    ch = clickhouse_connect.get_client(**CH)
    problems: list[str] = []
    warnings: list[str] = []
    rows = measures()
    views = {r[0] for r in ch.query(
        "SELECT name FROM system.tables WHERE database = %(db)s AND startsWith(name, 'kv_')",
        parameters={"db": REPORTING_DB}).result_rows}
    measure_views = {v for v in views if not v.startswith("kv__")}
    by_id = {m["id"]: m for m in rows}

    for m in rows:
        if m["build_status"] == "live" and f"kv_{m['id']}" not in measure_views:
            problems.append(f"{m['id']}: live but {REPORTING_DB}.kv_{m['id']} is missing")
        if m["build_status"] == "error":
            problems.append(f"{m['id']}: last build failed: {m['build_error']}")
    for v in sorted(measure_views):
        if v[3:] not in by_id:
            problems.append(f"{REPORTING_DB}.{v}: no measure defines it (orphan)")
    for name in ("kv__catalog", "kv__status", "kv__thresholds", "kv__metrics"):
        if name not in views:
            problems.append(f"{REPORTING_DB}.{name} is missing")

    # kv__thresholds and kv__metrics read ct_plan tables since 7 Dec 2026 (ct-api writes a
    # whole set per update). The definitions must no longer hold VALUES, and each view must
    # return exactly what the newest row of metric_sync_log says was written.
    problems += metric_sync_problems(ch, views)

    refreshes = {r[0]: r[1:] for r in ch.query(
        "SELECT view, status, exception, last_success_time, last_success_duration_ms "
        "FROM system.view_refreshes WHERE database = %(db)s", parameters={"db": METRIC_DB}).result_rows}
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    for m in rows:
        if m.get("built_mode") != "preagg":
            continue
        mv = f"agg_{m['id']}_mv"
        if mv not in refreshes and f"agg_{m['id']}_hot_mv" not in refreshes:
            problems.append(f"{m['id']}: pre-aggregated but {METRIC_DB}.{mv} is missing")
            continue
        for view in (mv, f"agg_{m['id']}_hot_mv", f"agg_{m['id']}_cold_mv"):
            if view not in refreshes:
                continue
            status, exception, last_ok, duration_ms = refreshes[view]
            if exception:
                problems.append(f"{m['id']}: {view} refresh failed: {exception.splitlines()[0]}")
            interval_s = 60 * (m.get("effective_refresh_minutes") or 2)
            if view.endswith("_cold_mv"):
                if last_ok is None or (now - last_ok).total_seconds() > COLD_MAX_AGE_HOURS * 3600:
                    problems.append(f"{m['id']}: history table last refreshed {last_ok}, over {COLD_MAX_AGE_HOURS} h ago")
                continue
            if last_ok is None or (now - last_ok).total_seconds() > 2 * interval_s:
                problems.append(f"{m['id']}: stale, last refreshed {last_ok} (every {interval_s // 60} min)")
            if duration_ms and duration_ms > interval_s * 1000 / 2:
                warnings.append(f"{m['id']}: refresh takes {duration_ms / 1000:.0f} s, over half its "
                                f"{interval_s // 60} min interval; consider splitting it (Phase 7)")

    for w in warnings:
        print(f"  WARN   {w}")
    for p in problems:
        print(f"  FAIL   {p}")
    print(f"{len(rows)} measures, {len(measure_views)} views, {len(problems)} problems, {len(warnings)} warnings")
    return 1 if problems else 0


def cmd_reconcile(args) -> int:
    failed = 0
    for m in measures():
        if m["build_status"] != "live" or m["type"] not in ("SUM", "COUNT"):
            continue
        r = requests.get(f"{CT_API}/accumulators/{m['id']}/reconcile", params={"days": args.days}, timeout=600)
        if not r.ok:
            print(f"  ERROR  {m['id']}: {r.json().get('detail', r.text)}")
            failed += 1
            continue
        out = r.json()
        flag = "ok    " if out["equal"] else "DIFF  "
        failed += 0 if out["equal"] else 1
        print(f"  {flag} {m['id']:<30} view {out['view']:>18,.2f}   source {out['source']:>18,.2f}")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate")
    sub.add_parser("apply")
    sub.add_parser("check")
    rc = sub.add_parser("reconcile")
    rc.add_argument("--days", type=int, default=30)
    args = p.parse_args()
    return {"generate": cmd_generate, "apply": cmd_apply, "check": cmd_check,
            "reconcile": cmd_reconcile}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
