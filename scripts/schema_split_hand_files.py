#!/usr/bin/env python
"""Split the hand-written ClickHouse SQL into one file per object under clickhouse/schema/.

One-off (schema manager plan, Task 1.2), kept so the split can be redone and checked.
After it has run, clickhouse/schema/ is the design of record for hand objects and the
source files carry a header saying so.

    python scripts/schema_split_hand_files.py            # report what it would write
    python scripts/schema_split_hand_files.py --write    # write the files

Layout: clickhouse/schema/<database>/<kind>/<name>.sql, with `_server` as the database
of server-level objects (role, user, settings_profile, quota, grant). Database objects
are one statement per file. Server objects may hold several, in source order: a grant
file holds every GRANT and REVOKE for one grantee, a profile file its CREATE and any
ALTER. Users carry `{password}` instead of a password and name the env var it comes
from (plan P9); ct-api substitutes it, Houseplant never sees a user file.

Each file starts with a header the registry reads:
    -- object: ct_reporting.dv_item
    -- kind: view
    -- min_ch_version: 24.4          (when the DDL needs it)
    -- source: <file it was split from>
followed by the comment block that preceded the statement in the source.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import sys
from dataclasses import dataclass, field

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "clickhouse", "schema")
SERVER = "_server"

SOURCES = [
    "scripts/clickhouse/reporting/reporting_00_database.sql",
    "scripts/clickhouse/reporting/reporting_20_dictionaries.sql",
    "scripts/clickhouse/reporting/reporting_30_calendar.sql",
    "scripts/clickhouse/reporting/reporting_40_curated_views.sql",
    "scripts/clickhouse/reporting/reporting_50_roles_grants.sql",
    "clickhouse/access/ct_metric_builder.sql",
    "clickhouse/access/ct_ai_user.sql",
    "clickhouse/views/ct_events.v_pr_lifecycle.sql",
    "clickhouse/views/ct_master.v_task_cycle_times.sql",
    "clickhouse/snapshots/pallet_eod.sql",
]
STEP70 = "scripts/clickhouse/reporting/reporting_70_tenant_scope.py"

# Env var each user's password comes from (plan P9).
PASSWORD_ENV = {
    "ct_metric_builder": "CLICKHOUSE_BUILDER_PASSWORD",
    "ct_ai": "CLICKHOUSE_AI_PASSWORD",
    "test_analyst": "CLICKHOUSE_TEST_ANALYST_PASSWORD",
}

SERVER_KINDS = {"role", "user", "settings_profile", "quota", "grant"}

_IDENT = r"[A-Za-z_][\w.]*"
_CREATE = re.compile(
    r"^CREATE\s+(?:OR\s+REPLACE\s+)?"
    r"(DATABASE|TABLE|MATERIALIZED\s+VIEW|VIEW|DICTIONARY|FUNCTION|ROLE|USER|SETTINGS\s+PROFILE|QUOTA|ROW\s+POLICY)"
    r"\s+(?:OR\s+REPLACE\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(" + _IDENT + ")",
    re.IGNORECASE)
_ALTER_PROFILE = re.compile(r"^ALTER\s+SETTINGS\s+PROFILE\s+(" + _IDENT + ")", re.IGNORECASE)
_GRANT = re.compile(r"^GRANT\s+(.+?)\s+TO\s+(.+?)(\s+WITH\s+.*)?$", re.IGNORECASE | re.DOTALL)
_REVOKE = re.compile(r"^REVOKE\s+(.+?)\s+FROM\s+(.+)$", re.IGNORECASE | re.DOTALL)
_PASSWORD = re.compile(r"(IDENTIFIED\s+(?:WITH\s+\w+\s+)?BY\s+)'[^']*'", re.IGNORECASE)


# --------------------------------------------------------------------------- splitting

def split_statements(text: str) -> list[tuple[str, str]]:
    """(leading comments, statement) pairs, split on `;` outside quotes and comments.
    A trailing chunk with no statement is dropped."""
    out, buf, i, n = [], [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    if j + 1 < n and text[j + 1] == c:      # '' inside a string
                        j += 2
                        continue
                    break
                j += 1
            buf.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            buf.append(text[i:j])
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            buf.append(text[i:j])
            i = j
        elif c == ";":
            out.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(c)
            i += 1
    out.append("".join(buf))
    pairs = []
    for chunk in out:
        comments, body, started = [], [], False
        for line in chunk.strip("\n").splitlines():
            if not started and (line.strip().startswith("--") or not line.strip()):
                comments.append(line)
            else:
                started = True
                body.append(line)
        stmt = "\n".join(body).strip()
        if stmt:
            pairs.append(("\n".join(_trim_blank(comments)), stmt))
    return pairs


def _trim_blank(lines: list[str]) -> list[str]:
    """The comment block that belongs to the statement: the lines after the last blank
    line, so a section banner further up stays with the source file."""
    block: list[str] = []
    for line in lines:
        block = [] if not line.strip() else block + [line]
    # Drop banner rules (==== lines) that open a section rather than describe an object.
    return [ln for ln in block if not re.fullmatch(r"--\s*=+\s*", ln.strip())]


# --------------------------------------------------------------------------- objects

@dataclass
class HandObject:
    database: str
    kind: str
    name: str
    source: str
    statements: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)

    @property
    def path(self) -> str:
        return os.path.join(OUT, self.database, self.kind, f"{self.name}.sql")

    @property
    def qualified(self) -> str:
        return f"{self.database}.{self.name}" if self.database != SERVER else self.name

    def min_ch_version(self) -> str | None:
        sql = "\n".join(self.statements).upper()
        if re.search(r"\bREFRESH\s+(EVERY|AFTER)\b", sql):
            return "24.8"
        if "SQL SECURITY" in sql or "DEFINER" in sql:
            return "24.4"
        return None

    def render(self) -> str:
        head = [f"-- object: {self.qualified}", f"-- kind: {self.kind}"]
        if v := self.min_ch_version():
            head.append(f"-- min_ch_version: {v}")
        if self.kind == "user":
            head.append(f"-- password_env: {PASSWORD_ENV.get(self.name, 'CLICKHOUSE_' + self.name.upper() + '_PASSWORD')}")
        head.append(f"-- source: {self.source}")
        parts = ["\n".join(head)]
        for comment, stmt in zip(self.comments, self.statements):
            parts.append(f"{comment}\n{stmt};" if comment else f"{stmt};")
        return "\n\n".join(parts) + "\n"


def _kind(word: str) -> str:
    return re.sub(r"\s+", "_", word.strip().lower())


def _split_name(qualified: str, kind: str) -> tuple[str, str]:
    if kind in SERVER_KINDS:
        return SERVER, qualified
    if kind == "database":
        return qualified, qualified
    db, _, name = qualified.partition(".")
    if not name:
        raise ValueError(f"{kind} {qualified!r} is not fully qualified")
    return db, name


def _grantees(text: str) -> list[str]:
    return [g.strip() for g in text.split(",") if g.strip()]


class Collector:
    def __init__(self):
        self.objects: dict[tuple[str, str, str], HandObject] = {}
        self.skipped: list[tuple[str, str]] = []

    def _get(self, database, kind, name, source) -> HandObject:
        key = (database, kind, name)
        if key not in self.objects:
            self.objects[key] = HandObject(database, kind, name, source)
        return self.objects[key]

    def add(self, source: str, comments: str, stmt: str) -> None:
        head = re.sub(r"\s+", " ", stmt[:300]).strip()
        if m := _CREATE.match(head):
            kind = _kind(m.group(1))
            db, name = _split_name(m.group(2), kind)
            obj = self._get(db, kind, name, source)
            if kind == "user":
                stmt = _PASSWORD.sub("IDENTIFIED WITH sha256_password BY '{password}'", stmt)
                comments = ("-- The password is never in this file: ct-api puts in the value of the\n"
                            "-- env var named in password_env when it creates the user (plan P9).")
            if obj.statements and kind not in SERVER_KINDS:
                raise ValueError(f"{obj.qualified} is created twice ({source})")
            obj.statements.append(stmt)
            obj.comments.append(comments)
        elif m := _ALTER_PROFILE.match(head):
            obj = self._get(SERVER, "settings_profile", m.group(1), source)
            obj.statements.append(stmt)
            obj.comments.append(comments)
        elif m := _GRANT.match(re.sub(r"\s+", " ", stmt).strip()):
            what, to, tail = m.group(1), m.group(2), m.group(3) or ""
            for grantee in _grantees(to):
                obj = self._get(SERVER, "grant", grantee, source)
                obj.statements.append(f"GRANT {what} TO {grantee}{tail}")
                obj.comments.append(comments)
        elif m := _REVOKE.match(re.sub(r"\s+", " ", stmt).strip()):
            what, frm = m.group(1), m.group(2)
            for grantee in _grantees(frm):
                obj = self._get(SERVER, "grant", grantee, source)
                obj.statements.append(f"REVOKE {what} FROM {grantee}")
                obj.comments.append(comments)
        else:
            self.skipped.append((source, head[:90]))


def step70_admin_sql() -> list[str]:
    """ADMIN_SQL from step 70, read without importing it (the script exits without a
    ClickHouse password)."""
    tree = ast.parse(open(os.path.join(REPO, STEP70), encoding="utf-8").read())
    roles = ("ct_powerbi_reader", "ct_app_reader")
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ADMIN_SQL" for t in node.targets):
            # The list only refers to READER_ROLES (the profile's TO clause).
            expr = ast.Expression(node.value)
            return eval(compile(expr, STEP70, "eval"), {"READER_ROLES": roles})  # noqa: S307
    raise ValueError("ADMIN_SQL not found in step 70")


def plan_tables() -> list[tuple[str, str]]:
    """The ct_plan tables, from ct-api's own DDL (they stay ensured at startup too)."""
    sys.path.insert(0, os.path.join(REPO, "ct_api"))
    from app.budgets import ddl as budget_ddl            # noqa: E402
    from app.parameters import ddl as parameter_ddl      # noqa: E402
    return [("ct_api/app/budgets/ddl.py", budget_ddl.TABLE_DDL),
            ("ct_api/app/parameters/ddl.py", parameter_ddl.TABLE_DDL)]


def collect() -> Collector:
    col = Collector()
    for rel in SOURCES:
        text = open(os.path.join(REPO, rel), encoding="utf-8").read()
        for comments, stmt in split_statements(text):
            col.add(rel, comments, stmt)
    for stmt in step70_admin_sql():
        col.add(STEP70, "", stmt)
    for rel, stmt in plan_tables():
        col.add(rel, "", stmt.strip().rstrip(";"))
    # The writers create these with CREATE DATABASE IF NOT EXISTS before their first
    # table; a new server needs them before any hand object that reads them.
    for db, who in (("ct_master", "ct_replica_writer/sinks.py"), ("ct_events", "ct_writer")):
        col.add(who, "", f"CREATE DATABASE IF NOT EXISTS {db}")
    return col


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="write the files (default: report only)")
    args = ap.parse_args()

    col = collect()
    by_kind: dict[str, int] = {}
    for obj in col.objects.values():
        by_kind[obj.kind] = by_kind.get(obj.kind, 0) + 1
        if args.write:
            os.makedirs(os.path.dirname(obj.path), exist_ok=True)
            with open(obj.path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(obj.render())
    print(f"{len(col.objects)} objects: " + ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items())))
    for source, head in col.skipped:
        print(f"  skipped (not an object definition): {source}: {head}")
    print("written to clickhouse/schema/" if args.write else "dry run -- pass --write to write the files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
