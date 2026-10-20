"""Propose `up` and `down` SQL for each object in a change (spec, "Changes and
migrations", step 2; plan Task 2.4).

The rules it can handle; anything else is left blank with a note for the author:
  * new object: up = the file; down = DROP ... IF EXISTS.
  * dropped object: up = DROP; down = the text it had (`before_sql`, P6).
  * view or dictionary changed: up = CREATE OR REPLACE; down = the previous text.
    A materialized view is dropped and created (there is no OR REPLACE for one).
  * table with only added columns (live columns on the reference against the file's,
    by name): up = ADD COLUMN IF NOT EXISTS; down = DROP COLUMN IF EXISTS.
  * anything else on a table: blank, "needs a rebuild".
  * a generated object: the author writes the ALTER for tables that already exist; a
    MODIFY TTL gets its down from the live TTL.
Production copies development; test inherits it.
"""
from __future__ import annotations

import re

from app.schema.columns import table_columns
from app.schema.registry import SERVER, statements_of
from app.schema.sqltext import strip_comments

REBUILD_NOTE = "needs a rebuild; see scripts/rebuild_replica_tables.py"
SERVER_DROP = {"role": "ROLE", "user": "USER", "quota": "QUOTA", "settings_profile": "SETTINGS PROFILE"}


def qualified(entry: dict) -> str:
    return entry["name"] if entry["database"] == SERVER else f"{entry['database']}.{entry['name']}"


def sql_of(text: str | None) -> str:
    """A file's statements without its header or comments, `;`-terminated."""
    if not text:
        return ""
    body = strip_comments(statements_of(text)).strip()
    return body if body.endswith(";") or not body else body + ";"


def drop_sql(entry: dict) -> str | None:
    kind, q = entry["kind"], qualified(entry)
    if kind in ("table",):
        return f"DROP TABLE IF EXISTS {q};"
    if kind in ("view", "materialized_view"):
        return f"DROP VIEW IF EXISTS {q};"
    if kind == "dictionary":
        return f"DROP DICTIONARY IF EXISTS {q};"
    if kind == "database":
        return f"DROP DATABASE IF EXISTS {q};"
    if kind in SERVER_DROP:
        return f"DROP {SERVER_DROP[kind]} IF EXISTS {q};"
    if kind == "row_policy":
        short, _, table = entry["name"].partition("@")
        return f"DROP ROW POLICY IF EXISTS {short} ON {entry['database']}.{table};"
    return None


def _ttl(create_sql: str) -> str | None:
    m = re.search(r"\bTTL\s+(.+?)(?:\s+SETTINGS\b|\s+COMMENT\b|$)", re.sub(r"\s+", " ", create_sql))
    return m.group(1).strip() if m else None


def _both(up: str, down: str, note: str | None = None) -> dict:
    return {"up": {"development": up, "production": up},
            "down": {"development": down, "production": down}, "note": note}


def propose(entry: dict, live_columns: list[tuple[str, str]] | None = None,
            live_ddl: str | None = None) -> dict:
    """Fill `up`, `down` and `note` for one change entry. `live_columns` are
    system.columns (name, type) on the reference and `live_ddl` its create_table_query;
    only the table rules need them."""
    kind, action = entry["kind"], entry["action"]
    before, after = sql_of(entry.get("before_sql")), sql_of(entry.get("after_sql"))

    if kind == "user":
        return _both("", "", "users are not migrated (they carry a password): bootstrap and "
                             "the target's Users action create them (plan P9)")
    if entry.get("origin", "hand") != "hand":
        return _propose_generated(entry, live_ddl)

    if action == "create":
        down = drop_sql(entry) or ""
        note = None if down else "write the down by hand (a grant file has no DROP)"
        return _both(after, down, note)
    if action == "drop":
        up = drop_sql(entry) or ""
        note = "dropping a database drops everything in it" if kind == "database" else None
        return _both(up, before, note)
    if kind in ("view", "dictionary"):
        return _both(after, before)
    if kind == "materialized_view":
        drop = drop_sql(entry)
        return _both(f"{drop}\n{after}", f"{drop}\n{before}",
                     "the view is dropped and created again; an MV without TO <table> loses its data")
    if kind == "grant":
        return _both(after, before, "down applies the previous grants; it revokes only what the "
                                    "file revokes itself (start the file with REVOKE ALL to make it exact)")
    if kind == "table":
        return _propose_table(entry, after, live_columns)
    return _both(after, before, f"check the down: a {kind} is re-created from its previous text")


def _propose_table(entry: dict, after: str, live_columns) -> dict:
    wanted = table_columns(after)
    if wanted is None or live_columns is None:
        return _both("", "", f"could not compare the column lists; {REBUILD_NOTE}")
    have = [n for n, _ in live_columns]
    wanted_names = [n for n, _ in wanted]
    removed = [n for n in have if n not in wanted_names]
    if removed:
        return _both("", "", f"columns removed ({', '.join(removed)}): {REBUILD_NOTE}")
    added = [(i, n, d) for i, (n, d) in enumerate(wanted) if n not in have]
    if not added:
        return _both("", "", f"no column was added; another change to a table (engine, keys, "
                             f"partition, types) {REBUILD_NOTE}")
    q = qualified(entry)
    ups, downs = [], []
    for i, name, definition in added:
        where = f" AFTER `{wanted_names[i - 1]}`" if i > 0 else " FIRST"
        ups.append(f"ALTER TABLE {q} ADD COLUMN IF NOT EXISTS `{name}` {definition}{where};")
        downs.append(f"ALTER TABLE {q} DROP COLUMN IF EXISTS `{name}`;")
    note = "only added columns are generated; a changed type or key elsewhere in the file is not"
    return _both("\n".join(ups), "\n".join(reversed(downs)), note)


def _propose_generated(entry: dict, live_ddl: str | None) -> dict:
    """A generated object: the author's ALTER for tables that already exist. The only down
    worked out here is the one for MODIFY TTL."""
    up = (entry.get("up") or {}).get("development", "").strip()
    note = ("generated object: write the ALTER that brings existing tables to the new shape, "
            "and change the generator (or the feed setting) in the same change")
    if not up:
        return _both("", "", note)
    down = (entry.get("down") or {}).get("development", "").strip()
    if not down and re.search(r"\bMODIFY\s+TTL\b", up, re.I):
        old = _ttl(live_ddl or "")
        q = qualified(entry)
        down = f"ALTER TABLE {q} MODIFY TTL {old};" if old else f"ALTER TABLE {q} REMOVE TTL;"
    return _both(up if up.endswith(";") else up + ";", down, note)
