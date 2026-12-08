"""The checks a built server must pass (spec, "Targets and bootstrap", step 6):

    reporting_90_smoke_tests.sql   COUNT statements must run; ASSERT statements return no rows
    reporting_95_source_check.sql  its zero-row drift checks (section 2)
    clickhouse/schema/invariants.sql
    step 60 check                  every live measure has its view, refreshes are not failing
    metric sync                    kv__thresholds and kv__metrics show the newest set in full
    step 70 check                  every tenant table has its policy, every reader a tenant

Run against any target, with that target's client. Each returns a list of results
{name, ok, detail}; nothing here raises on a failing check.
"""
from __future__ import annotations

import os
import re

from app.metrics import catalog, ddl, tenant_scope
from app.schema.check import load_invariants
from app.schema.registry import schema_root
from app.schema.sqltext import scan, strip_comments

REPORTING_DIR = os.getenv("CT_REPORTING_SCRIPTS", "")


def _reporting_file(name: str) -> str | None:
    """The numbered SQL files live in scripts/clickhouse/reporting/, which the ct-api
    image does not have; the clickhouse/ mount's parent is the repo in host mode, and the
    compose service mounts the folder at CT_REPORTING_SCRIPTS."""
    for base in (REPORTING_DIR, os.path.join(os.path.dirname(schema_root()), "scripts", "clickhouse", "reporting")):
        if base and os.path.isfile(os.path.join(base, name)):
            return os.path.join(base, name)
    return None


def _label(chunk: str) -> tuple[str, str]:
    """(ASSERT | COUNT | SQL, its comment line) from the comments before a statement."""
    found = re.findall(r"^--\s*(ASSERT|COUNT)\s*:\s*(.*)$", chunk, re.M)
    if found:
        return found[-1][0], found[-1][1].strip()
    m = re.findall(r"^--\s*(\d+[a-z]?\..*)$", chunk, re.M)
    return "SQL", (m[-1].strip() if m else "")


def run_file(ch, path: str, assert_all: bool = False, only_section: str | None = None) -> list[dict]:
    """Run every statement of a labelled SQL file. ASSERT (or every statement when
    `assert_all`) must return no rows; the rest must only run."""
    text = open(path, encoding="utf-8").read()
    if only_section:
        start = text.find(only_section)
        text = text[start:] if start >= 0 else text
        stop = re.search(r"^-- 3\. ", text, re.M)
        text = text[:stop.start()] if stop else text
    out = []
    # scan() splits on `;` outside strings and comments and keeps each statement's
    # leading comments, which carry its ASSERT / COUNT label.
    for chunk in scan(text).statements:
        sql = strip_comments(chunk).strip()
        if not sql or not scan(sql).statements:
            continue
        kind, title = _label(chunk)
        must_be_empty = kind == "ASSERT" or assert_all
        try:
            rows = ch.query(sql)
            ok = not rows if must_be_empty else True
            detail = f"{len(rows)} row(s)" + (f": {[list(map(str, r))[:3] for r in rows[:3]]}" if rows and must_be_empty else "")
        except Exception as e:  # noqa: BLE001
            ok, detail = False, str(e).splitlines()[0][:300]
        out.append({"name": f"{os.path.basename(path)}: {title or sql[:60]}", "ok": ok,
                    "kind": "ASSERT" if must_be_empty else "COUNT", "detail": detail})
    return out


def invariants(ch) -> list[dict]:
    out = []
    for inv in load_invariants():
        try:
            rows = ch.query(inv.sql)
            out.append({"name": f"invariant {inv.name}", "ok": not rows, "kind": "ASSERT",
                        "detail": f"{len(rows)} row(s)"})
        except Exception as e:  # noqa: BLE001
            out.append({"name": f"invariant {inv.name}", "ok": False, "kind": "ASSERT",
                        "detail": str(e).splitlines()[0][:300]})
    return out


def step60(ch, measures: list) -> list[dict]:
    """reporting_60_metrics.py check, against this target: live measures have a view,
    no orphan kv_ view, the support views exist, no refresh has failed."""
    problems = []
    views = {r[0] for r in ch.query(
        "SELECT name FROM system.tables WHERE database = 'ct_reporting' AND startsWith(name, 'kv_')")}
    measure_views = {v for v in views if not v.startswith("kv__")}
    ids = {m.id for m in measures}
    for m in measures:
        if m.build_status == "live" and f"kv_{m.id}" not in measure_views:
            problems.append(f"{m.id}: live but ct_reporting.kv_{m.id} is missing")
    for v in sorted(measure_views):
        if v[3:] not in ids:
            problems.append(f"ct_reporting.{v}: no measure defines it")
    for name in ("kv__catalog", "kv__status", "kv__thresholds", "kv__metrics"):
        if name not in views:
            problems.append(f"ct_reporting.{name} is missing")
    for view, exception in ch.query(
            "SELECT view, exception FROM system.view_refreshes WHERE database = 'ct_metric' AND exception != ''"):
        problems.append(f"ct_metric.{view} refresh failed: {exception.splitlines()[0][:200]}")
    return [{"name": "step 60 check", "ok": not problems, "kind": "ASSERT",
             "detail": "; ".join(problems[:10]) or f"{len(measure_views)} measure views"}]


def metric_sync(ch) -> list[dict]:
    """kv__thresholds and kv__metrics read ct_plan tables (7 Dec 2026): each must return
    the row count the newest ct_plan.metric_sync_log row says it wrote. A view that is
    empty, or short, means the tables and the log have come apart -- a hand edit, a lost
    update, or a view still pointing at an older set."""
    from app.metrics import support_ddl as sddl
    try:
        rows = ch.query(f"SELECT sync_version, threshold_rows, metric_rows "
                        f"FROM {sddl.LOG_TABLE} ORDER BY sync_version DESC LIMIT 1")
        if not rows:
            return [{"name": "metric sync", "ok": False, "kind": "ASSERT",
                     "detail": f"{sddl.LOG_TABLE} is empty: nothing has been written yet"}]
        version, want_th, want_me = int(rows[0][0]), int(rows[0][1]), int(rows[0][2])
        live_th = ch.query(f"SELECT count() FROM {ddl.REPORTING_DB}.{catalog.THRESHOLDS}")[0][0]
        live_me = ch.query(f"SELECT count() FROM {ddl.REPORTING_DB}.{catalog.METRICS}")[0][0]
        problems = []
        if int(live_th) != want_th:
            problems.append(f"{catalog.THRESHOLDS} returns {live_th} rows, not {want_th}")
        if int(live_me) != want_me:
            problems.append(f"{catalog.METRICS} returns {live_me} rows, not {want_me}")
        return [{"name": "metric sync", "ok": not problems, "kind": "ASSERT",
                 "detail": "; ".join(problems) or f"set {version}: {want_th} threshold, "
                                                  f"{want_me} metric row(s)"}]
    except Exception as e:  # noqa: BLE001
        return [{"name": "metric sync", "ok": False, "kind": "ASSERT",
                 "detail": str(e).splitlines()[0][:300]}]


def step70(ch) -> list[dict]:
    try:
        rows = [ch.query(sql) for sql in (tenant_scope.TENANT_TABLES_SQL, tenant_scope.POLICIES_SQL,
                                          tenant_scope.READERS_SQL, tenant_scope.MAPPED_SQL)]
        r = tenant_scope.evaluate(*rows)
        detail = (f"{r['tables_checked']} tables; without policy: {r['missing_policies'][:5]}; "
                  f"unmapped readers: {r['unmapped_readers']}")
        return [{"name": "step 70 check", "ok": r["ok"], "kind": "ASSERT", "detail": detail}]
    except Exception as e:  # noqa: BLE001
        return [{"name": "step 70 check", "ok": False, "kind": "ASSERT", "detail": str(e).splitlines()[0][:300]}]


def run_all(ch, measures: list) -> list[dict]:
    out = []
    for name, kwargs in (("reporting_90_smoke_tests.sql", {}),
                         ("reporting_95_source_check.sql", {"assert_all": True, "only_section": "-- 2. Drift check"})):
        path = _reporting_file(name)
        if path is None:
            out.append({"name": name, "ok": False, "kind": "ASSERT", "detail": "file not found in the image"})
        else:
            out += run_file(ch, path, **kwargs)
    return out + invariants(ch) + step60(ch, measures) + metric_sync(ch) + step70(ch)
