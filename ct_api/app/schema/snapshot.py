"""The full desired schema as one SQL file (spec, "Versions and snapshots"; plan Task 2.6).

Every hand object's file plus every generated object's DDL, in dependency order, one
statement per object, `;`-terminated, with a header naming the migrations it includes.
It is the file a customer gets to build a server by hand, and the file to diff two
releases with.

Until the generators move into ct-api (Phase 3) a generated object's DDL is the
reference server's `create_table_query`, made portable: Cloud's Shared engines become
the plain ones and UUIDs go. The stored file holds PASSWORD_TOKEN where a user's password goes
(P9); every download replaces each with a fresh random password (`with_passwords`), so
neither the repo nor two downloads share one.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import SchemaObject
from app.schema import migration_file, registry
from app.schema.introspect import TABLES_SQL
from app.schema.registry import SERVER
from app.schema.sqltext import strip_comments

_SHARED = re.compile(r"\bShared(\w*MergeTree)\(\s*'[^']*'\s*,\s*'[^']*'\s*(?:,\s*)?")
_EMPTY_ARGS = re.compile(r"\b(\w*MergeTree)\(\s*\)")
_UUID = re.compile(r"\s+UUID\s+'[0-9a-fA-F-]{36}'")

PASSWORD_TOKEN = "__SET_PASSWORD__"

# Server objects first, grants included: a view or refreshable MV is checked against its
# definer's rights when it is created (an agg_ MV owned by ct_metric_builder failed with
# ACCESS_DENIED when the grants came last), and ClickHouse grants by name, so a grant does
# not need its object to exist yet. Then the topological order of the rest.
FIRST = ("database", "role", "settings_profile", "user", "quota", "grant")
LAST: tuple[str, ...] = ()


def portable(ddl: str) -> str:
    s = _UUID.sub("", ddl)
    s = _SHARED.sub(r"\1(", s)
    return _EMPTY_ARGS.sub(r"\1", s)


def topo(objects: list[SchemaObject]) -> list[SchemaObject]:
    """Depth-first order over depends_on; a cycle is an error naming its objects."""
    by_id = {o.id: o for o in objects}
    done: set[str] = set()
    path: list[str] = []
    out: list[SchemaObject] = []

    def visit(o: SchemaObject) -> None:
        if o.id in done:
            return
        if o.id in path:
            cycle = path[path.index(o.id):] + [o.id]
            raise ValueError("dependency cycle: " + " -> ".join(cycle))
        path.append(o.id)
        for d in sorted(o.depends_on or []):
            if d in by_id:
                visit(by_id[d])
        path.pop()
        done.add(o.id)
        out.append(o)

    for o in sorted(objects, key=lambda o: o.id):
        visit(o)
    return out


def ordered_objects(objects: list[SchemaObject]) -> list[SchemaObject]:
    """Server objects first in FIRST's order, then the rest by dependency."""
    def rank(o: SchemaObject) -> int:
        return FIRST.index(o.kind) if o.kind in FIRST else (len(FIRST) + 1 if o.kind in LAST else len(FIRST))

    out: list[SchemaObject] = []
    for r in sorted({rank(o) for o in objects}):
        out += topo([o for o in objects if rank(o) == r])
    return out


_IDEMPOTENT = [
    (re.compile(r"^\s*CREATE\s+TABLE\s+(?!IF\s+NOT\s+EXISTS)", re.I), "CREATE TABLE IF NOT EXISTS "),
    (re.compile(r"^\s*CREATE\s+VIEW\s+", re.I), "CREATE OR REPLACE VIEW "),
    (re.compile(r"^\s*CREATE\s+MATERIALIZED\s+VIEW\s+(?!IF\s+NOT\s+EXISTS)", re.I), "CREATE MATERIALIZED VIEW IF NOT EXISTS "),
    (re.compile(r"^\s*CREATE\s+DICTIONARY\s+", re.I), "CREATE OR REPLACE DICTIONARY "),
]


def idempotent(sql: str) -> str:
    """A live CREATE that can run again (bootstrap can be pressed twice)."""
    for rx, repl in _IDEMPOTENT:
        sql = rx.sub(repl, sql, count=1)
    return sql


def _statement(text: str) -> str:
    body = strip_comments(registry.statements_of(text)).strip()
    return body if body.endswith(";") else body + ";"


async def build(db: AsyncSession, ref, tag: str, migration_version: str,
                reference_name: str = "the reference") -> str:
    objects = (await db.execute(select(SchemaObject).where(SchemaObject.retired_at.is_(None)))).scalars().all()
    live = {f"{d}.{n}": ddl for d, n, _e, ddl in ref.query(TABLES_SQL)} if ref is not None else {}
    included = [v for v in migration_file.list_files() if v <= migration_version]

    ordered = ordered_objects(list(objects))

    parts, missing = [], []
    for o in ordered:
        q = o.name if o.database == SERVER else f"{o.database}.{o.name}"
        if o.ddl_file:
            text = registry.read_hand_file(o.ddl_file)
            if not text:
                missing.append(o.id)
                continue
            sql = _statement(text)
            if o.kind == "user":
                sql = sql.replace("'{password}'", f"'{PASSWORD_TOKEN}'")
        elif o.kind in ("table", "view", "materialized_view", "dictionary") and q in live:
            sql = portable(live[q]).rstrip(";") + ";"
        elif o.kind == "row_policy":
            short, _, table = o.name.partition("@")
            from app.metrics.ddl import build_tenant_policy_ddl
            sql = build_tenant_policy_ddl(f"{o.database}.{table}").rstrip(";") + ";"
        else:
            missing.append(o.id)
            continue
        parts.append(f"-- {o.id}\n{sql}")

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    header = [
        f"-- Control Tower ClickHouse schema, release {tag}",
        f"-- Migration version {migration_version}; generated {now} from the registry and {reference_name}.",
        f"-- Migrations included ({len(included)}): {', '.join(included) or 'none'}",
        "-- Users are created with a random password made for this download: set real ones with",
        "--   ALTER USER <name> IDENTIFIED WITH sha256_password BY '...'",
        "-- Data is not part of it: seed feeds with Seed Now or scripts/rebuild_replica_tables.py.",
        f"-- {len(parts)} statements.",
    ]
    if missing:
        header.append(f"-- Not included (no DDL available): {', '.join(missing[:50])}"
                      + (" ..." if len(missing) > 50 else ""))
    return "\n".join(header) + "\n\n" + "\n\n".join(parts) + "\n"


def with_passwords(text: str) -> str:
    """A download: every user password token becomes its own random password."""
    out, token = [], f"'{PASSWORD_TOKEN}'"
    parts = text.split(token)
    for i, part in enumerate(parts):
        out.append(part)
        if i < len(parts) - 1:
            out.append(f"'{secrets.token_urlsafe(24)}'")
    return "".join(out)
