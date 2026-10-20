#!/usr/bin/env python
"""Build the assistant's semantic catalogue from what the system already knows.

Sources, in order of authority:

  1. ClickHouse `system.tables` / `system.columns` -- structure, engines, row counts.
     Only tables that *actually exist* are catalogued, so the assistant is never told
     about the ~110 configured-but-unrun batch feeds.
  2. `batch_feeds` -- table descriptions and primary keys, joined on target table.
  3. `event_types` -- descriptions, field lists and current-table entity keys.
  4. The glossary and the domain patterns -- the human layer. Both are edited in ct-config
     (Schema -> Catalogue); domains are read from ct-api, falling back to
     `app/ai/seed/domains.yaml`, and `glossary.yaml` only seeds terms a new database lacks.

Everything derived is refreshed on every run. Everything a human has touched is left
alone: a row with `verified = true` never has its description, grain or domain
overwritten. That is what makes this safe to re-run after each new feed lands.

Sized for ~120 tables and ~10,000 columns. The value-sampling pass is the only part
that does not scale naively, so it batches per table, runs as the capped `ct_ai` user
and carries a per-table time budget.

Usage:
    python scripts/ai_catalog_bootstrap.py --dry-run
    python scripts/ai_catalog_bootstrap.py
    python scripts/ai_catalog_bootstrap.py --only ct_master --skip-samples
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
import time
import urllib.request
from dataclasses import dataclass, field

try:
    import clickhouse_connect
    import psycopg
except ImportError as e:                                    # pragma: no cover
    sys.exit(f"missing dependency: {e}. pip install clickhouse-connect 'psycopg[binary]' pyyaml")

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(REPO, "ct_api", "app", "ai", "seed")


def _load_dotenv() -> None:
    """Read the repo-root .env the way the compose services do.

    Sourcing it from a shell mangles values containing quotes or '#', and an unset
    DB_PASSWORD here fails as an authentication error rather than a missing variable,
    which is a confusing way to find out. Existing environment variables win.
    """
    path = os.path.join(REPO, ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            os.environ.setdefault(key, value)


_load_dotenv()

# ct_reporting: the dv_/rv_ views reports and measures read (and kv_ measure views).
DATABASES = ["ct", "ct_events", "ct_master", "ct_reporting"]
API = os.getenv("CT_API", "http://localhost:8001/api/v1")

_SLUG_RE = re.compile(r"[^a-z0-9]+")

# The classification rules live in the app package so they can be unit-tested; a wrong
# rule here is repeated confidently across ~10,000 columns rather than failing loudly.
sys.path.insert(0, os.path.join(REPO, "ct_api"))
from app.ai.catalog_rules import (           # noqa: E402
    GRAIN_BY_KIND, TIME_NAMES, build_search_text, cast_hint_for, column_role,
    is_hidden, pick_domain, preferred_view_for, table_kind,
)


def slug(name: str) -> str:
    return _SLUG_RE.sub("_", name.lower()).strip("_")


# --------------------------------------------------------------------------- inputs

def load_yaml(name: str) -> dict:
    """A seed file, or {} when it is gone: since the schema manager's Phase 4 (20 Oct 2026)
    the glossary and the domains live in ct_config and are edited in ct-config; the YAML
    files only seed a new database."""
    path = os.path.join(SEED, name)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_domains() -> tuple[list, list]:
    """(patterns, hidden) from ct-api (ct-config -> Schema -> Catalogue), else the YAML."""
    try:
        with urllib.request.urlopen(f"{API}/schema/catalog/domains", timeout=30) as r:
            d = json.load(r)
        if d.get("patterns"):
            return [[p["pattern"], p["domain"]] for p in d["patterns"]], list(d.get("hidden") or [])
    except Exception as e:  # noqa: BLE001
        print(f"  !! could not read domains from {API}: {e}  (falling back to domains.yaml)")
    y = load_yaml("domains.yaml")
    return y.get("patterns", []), y.get("hidden", [])


def api_get(path: str):
    try:
        with urllib.request.urlopen(f"{API}{path}", timeout=30) as r:
            return json.load(r)
    except Exception as e:
        print(f"  !! could not reach {API}{path}: {e}  (continuing without it)")
        return []


def ch_client(user: str, password: str):
    return clickhouse_connect.get_client(
        host=os.getenv("CH_HOST", "localhost"),
        port=int(os.getenv("CH_PORT", "8123")),
        secure=os.getenv("CH_SECURE", "false").lower() == "true",    # ClickHouse Cloud
        username=user, password=password,
    )


# --------------------------------------------------------------------------- model

@dataclass
class Col:
    name: str
    ch_type: str
    ordinal: int
    role: str = "dimension"
    cast_hint: str | None = None
    low_cardinality: bool = False
    sample_values: list = field(default_factory=list)


@dataclass
class Tbl:
    database: str
    table_name: str
    kind: str
    domain: str
    engine: str
    row_count: int
    needs_final: bool
    preferred_view: str | None
    entity_key: list
    time_column: str | None
    description: str | None
    grain: str | None
    source_ref: str | None
    hidden: bool = False
    columns: list = field(default_factory=list)

    @property
    def qualified(self) -> str:
        return f"{self.database}.{self.table_name}"


# --------------------------------------------------------------------------- main

def collect(ch, args, domains, hidden_patterns, feeds_by_table, events_by_slug) -> list[Tbl]:
    dbs = [args.only] if args.only else DATABASES
    placeholders = ",".join(f"'{d}'" for d in dbs)

    rows = ch.query(
        f"SELECT database, name, engine, total_rows FROM system.tables "
        f"WHERE database IN ({placeholders}) AND name NOT LIKE '.%' ORDER BY database, name"
    ).result_rows
    cols = ch.query(
        f"SELECT database, table, name, type, position FROM system.columns "
        f"WHERE database IN ({placeholders}) ORDER BY database, table, position"
    ).result_rows

    by_table: dict[tuple[str, str], list] = {}
    for db, tbl, name, ctype, pos in cols:
        by_table.setdefault((db, tbl), []).append((name, ctype, pos))

    names_by_db: dict[str, set[str]] = {}
    for db, name, _engine, _rows in rows:
        names_by_db.setdefault(db, set()).add(name)

    out: list[Tbl] = []
    for db, name, engine, total_rows in rows:
        kind = table_kind(db, name, engine)
        base = re.sub(r"_(raw|current)$", "", name)
        base = re.sub(r"^(v_|vh_)", "", base)

        feed = feeds_by_table.get(base) or feeds_by_table.get(name)
        event = events_by_slug.get(base) or events_by_slug.get(name)

        entity_key = []
        description = None
        source_ref = None
        if event:
            description = event.get("description")
            entity_key = [slug(k) for k in (event.get("current_entity_key") or [])]
            source_ref = f"event_type:{event['id']}"
        elif feed:
            description = feed.get("description")
            entity_key = [slug(k) for k in (feed.get("primary_key_columns") or [])]
            source_ref = f"batch_feed:{feed['id']}"

        col_names = [c[0] for c in by_table.get((db, name), [])]
        time_column = next((t for t in TIME_NAMES if t in col_names), None)

        grain = GRAIN_BY_KIND.get(kind)

        t = Tbl(
            database=db, table_name=name, kind=kind,
            domain=pick_domain(name, domains),
            engine=engine, row_count=total_rows or 0,
            needs_final=engine.startswith("Replacing"),
            preferred_view=preferred_view_for(db, name, names_by_db.get(db, set())),
            entity_key=entity_key, time_column=time_column,
            description=description, grain=grain, source_ref=source_ref,
            hidden=is_hidden(name, hidden_patterns),
        )
        ek = set(entity_key)
        siblings = set(col_names)
        for cname, ctype, pos in by_table.get((db, name), []):
            role = column_role(cname, ctype, ek, time_column, siblings)
            t.columns.append(Col(
                name=cname, ch_type=ctype, ordinal=pos, role=role,
                cast_hint=cast_hint_for(cname, ctype, role, siblings),
            ))
        out.append(t)
    return out


def sample_values(ch_ai, tables: list[Tbl], budget_s: float) -> int:
    """Fill sample_values for low-cardinality dimensions.

    ~120 tables x ~20 dimension columns is far too many individual queries, so this
    asks one question per table (uniqExact across every candidate at once) and only
    then samples the handful that come back under the threshold.
    """
    filled = 0
    for t in tables:
        if t.row_count == 0 or t.kind == "master_view" or t.hidden:
            continue
        cands = [c for c in t.columns
                 if c.role == "dimension" and "String" in c.ch_type][:40]
        if not cands:
            continue
        started = time.monotonic()
        final = " FINAL" if t.needs_final else ""
        try:
            exprs = ", ".join(f"uniqExact({c.name})" for c in cands)
            counts = ch_ai.query(
                f"SELECT {exprs} FROM {t.qualified}{final}"
            ).result_rows[0]
        except Exception as e:
            print(f"  .. skipped cardinality on {t.qualified}: {str(e)[:70]}")
            continue

        for col, n in zip(cands, counts):
            if time.monotonic() - started > budget_s:
                print(f"  .. time budget reached on {t.qualified}; remaining columns skipped")
                break
            if not (0 < n <= 20):
                continue
            try:
                vals = ch_ai.query(
                    f"SELECT {col.name} FROM {t.qualified}{final} "
                    f"WHERE {col.name} IS NOT NULL GROUP BY {col.name} "
                    f"ORDER BY count() DESC LIMIT 20"
                ).result_rows
                col.sample_values = [str(v[0]) for v in vals]
                col.low_cardinality = True
                filled += 1
            except Exception:
                continue
    return filled


def upsert(conn, tables: list[Tbl], glossary: dict, dry: bool) -> dict:
    stats = {"tables_new": 0, "tables_updated": 0, "cols_new": 0, "cols_updated": 0,
             "terms_new": 0, "skipped_verified": 0}
    cur = conn.cursor()

    cur.execute("SELECT database, table_name, id, verified FROM ai_catalog_tables")
    existing = {(d, t): (i, v) for d, t, i, v in cur.fetchall()}

    for t in tables:
        key = (t.database, t.table_name)
        search = build_search_text(t.table_name, t.qualified, t.description, t.grain, t.domain)
        if key in existing:
            tid, verified = existing[key]
            if verified:
                stats["skipped_verified"] += 1
            else:
                stats["tables_updated"] += 1
                if not dry:
                    cur.execute(
                        "UPDATE ai_catalog_tables SET kind=%s, domain=%s, needs_final=%s, "
                        "preferred_view=%s, entity_key=%s, time_column=%s, source_ref=%s, "
                        "hidden=%s, row_count=%s, grain=COALESCE(grain,%s), "
                        "description=COALESCE(description,%s), search_text=%s, updated_at=now() "
                        "WHERE id=%s",
                        (t.kind, t.domain, t.needs_final, t.preferred_view,
                         json.dumps(t.entity_key), t.time_column, t.source_ref,
                         t.hidden, t.row_count, t.grain, t.description, search, tid))
            # row_count always refreshes, even on a verified row -- it is not an opinion
            if verified and not dry:
                cur.execute("UPDATE ai_catalog_tables SET row_count=%s WHERE id=%s",
                            (t.row_count, tid))
        else:
            stats["tables_new"] += 1
            tid = None
            if not dry:
                cur.execute(
                    "INSERT INTO ai_catalog_tables (id, database, table_name, kind, domain, "
                    "description, grain, needs_final, preferred_view, entity_key, time_column, "
                    "source_ref, tags, hidden, row_count, verified, search_text) "
                    "VALUES (gen_random_uuid()::text,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'[]',%s,%s,false,%s) "
                    "RETURNING id",
                    (t.database, t.table_name, t.kind, t.domain, t.description, t.grain,
                     t.needs_final, t.preferred_view, json.dumps(t.entity_key),
                     t.time_column, t.source_ref, t.hidden, t.row_count, search))
                tid = cur.fetchone()[0]
        if dry or tid is None:
            continue

        cur.execute("SELECT name, id, verified FROM ai_catalog_columns WHERE table_id=%s", (tid,))
        have = {n: (i, v) for n, i, v in cur.fetchall()}
        for c in t.columns:
            csearch = build_search_text(c.name, t.qualified, c.role)
            if c.name in have:
                cid, cverified = have[c.name]
                if cverified:
                    continue
                stats["cols_updated"] += 1
                cur.execute(
                    "UPDATE ai_catalog_columns SET ch_type=%s, ordinal=%s, role=%s, "
                    "cast_hint=%s, low_cardinality=%s, sample_values=%s, search_text=%s, "
                    "updated_at=now() WHERE id=%s",
                    (c.ch_type, c.ordinal, c.role, c.cast_hint, c.low_cardinality,
                     json.dumps(c.sample_values), csearch, cid))
            else:
                stats["cols_new"] += 1
                cur.execute(
                    "INSERT INTO ai_catalog_columns (id, table_id, name, ch_type, ordinal, "
                    "role, cast_hint, low_cardinality, sample_values, verified, search_text) "
                    "VALUES (gen_random_uuid()::text,%s,%s,%s,%s,%s,%s,%s,%s,false,%s)",
                    (tid, c.name, c.ch_type, c.ordinal, c.role, c.cast_hint,
                     c.low_cardinality, json.dumps(c.sample_values), csearch))

    for term in glossary.get("terms", []):
        name = term["term"]
        cur.execute("SELECT verified FROM ai_glossary WHERE term=%s", (name,))
        row = cur.fetchone()
        if row:
            if row[0]:
                stats["skipped_verified"] += 1
            continue
        stats["terms_new"] += 1
        if dry:
            continue
        definition = " ".join((term.get("definition") or "").split())
        cur.execute(
            "INSERT INTO ai_glossary (term, expansion, definition, see_also, verified, search_text) "
            "VALUES (%s,%s,%s,%s,false,%s) ON CONFLICT (term) DO UPDATE SET "
            "expansion=EXCLUDED.expansion, definition=EXCLUDED.definition, "
            "see_also=EXCLUDED.see_also, search_text=EXCLUDED.search_text, updated_at=now()",
            (name, term.get("expansion"), definition,
             json.dumps(term.get("see_also") or []),
             build_search_text(name, term.get("expansion"), definition)))

    if not dry:
        conn.commit()
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report, write nothing")
    ap.add_argument("--only", help="limit to one ClickHouse database")
    ap.add_argument("--skip-samples", action="store_true",
                    help="skip value sampling for a fast structural refresh")
    ap.add_argument("--table-budget", type=float, default=8.0,
                    help="seconds of sampling allowed per table")
    args = ap.parse_args()

    started = time.monotonic()
    domains, hidden_patterns = load_domains()
    glossary = load_yaml("glossary.yaml")
    print(f"loaded {len(domains)} domain patterns, {len(glossary.get('terms', []))} glossary terms")

    feeds = api_get("/batch-feeds")
    events = api_get("/event-types")
    feeds_by_table = {f["target_table"]: f for f in feeds if f.get("target_table")}
    events_by_slug = {slug(e["name"]): e for e in events}
    print(f"loaded {len(feeds)} batch feeds, {len(events)} event types")

    ch = ch_client(os.getenv("CH_USER", "ct"), os.getenv("CH_PASSWORD", "ct_local_pw"))
    tables = collect(ch, args, domains, hidden_patterns, feeds_by_table, events_by_slug)
    ncols = sum(len(t.columns) for t in tables)
    print(f"found {len(tables)} tables, {ncols} columns in ClickHouse")

    if not args.skip_samples:
        ch_ai = ch_client(os.getenv("CH_AI_USER", "ct_ai"),
                          os.getenv("CH_AI_PASSWORD", "ct_ai_local_pw"))
        filled = sample_values(ch_ai, tables, args.table_budget)
        print(f"sampled values for {filled} low-cardinality columns")

    by_domain: dict[str, int] = {}
    for t in tables:
        by_domain[t.domain] = by_domain.get(t.domain, 0) + 1
    print("domains: " + ", ".join(f"{k}={v}" for k, v in sorted(by_domain.items())))
    nhidden = sum(1 for t in tables if t.hidden)
    if nhidden:
        print(f"hidden: {nhidden} table(s) excluded from search and the prompt index")
    hinted = sum(1 for t in tables for c in t.columns if c.cast_hint)
    print(f"cast hints: {hinted} measure columns stored as text")

    password = os.getenv("DB_PASSWORD", "")
    if not password:
        print("\n!! DB_PASSWORD is not set and no .env was found at the repo root.")
        return 1
    dsn = (f"host={os.getenv('PG_HOST_LOCAL', 'localhost')} port={os.getenv('PG_PORT', '5441')} "
           f"dbname=ct_config user={os.getenv('PG_USER', 'csnx')} password={password}")
    with psycopg.connect(dsn) as conn:
        stats = upsert(conn, tables, glossary, args.dry_run)

    print("\n" + ("DRY RUN -- nothing written" if args.dry_run else "written"))
    for k, v in stats.items():
        print(f"  {k:<18} {v}")
    print(f"  {'elapsed':<18} {time.monotonic() - started:.1f}s")
    if by_domain.get("other"):
        print(f"\n  note: {by_domain['other']} table(s) landed in domain 'other' -- "
              f"add a pattern in ct-config (Schema -> Catalogue -> Domains) rather than editing rows by hand")
    return 0


if __name__ == "__main__":
    sys.exit(main())
