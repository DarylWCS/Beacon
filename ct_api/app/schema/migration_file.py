"""Houseplant migration files: write them, read them, validate them (plan Task 2.3).

A file is clickhouse/ch/migrations/<version>_<slug>.yml:

    version: "20261019153000"
    name: "TTL on scwt_task_raw"
    table: "ct_master.scwt_task_raw"
    development: &development
      up: |
        ALTER TABLE ...;
      down: |
        ALTER TABLE ...;
    test: *development
    production:
      up: |
        ...

Houseplant takes the version from the file name, reads the section named by
HOUSEPLANT_ENV, passes `up`/`down` through Python str.format (so every literal brace is
written doubled) and splits on every `;`. The writer escapes; the validator proves a
file round-trips and will not be split wrongly before it is saved.

`name` and `table` are written as double-quoted strings. Unquoted, a change title such as
"dv_received_pallet: one row per pallet" is not valid YAML (`: ` starts a mapping), and
Houseplant failed on it at apply time (3 Nov 2026).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import yaml

from app.schema.registry import schema_root
from app.schema.sqltext import idempotency_warnings, scan

ENVIRONMENTS = ("development", "test", "production")
MIGRATIONS_DIR = os.path.join("ch", "migrations")
_VERSION = re.compile(r"^\d{14}$")


def migrations_dir(root: str | None = None) -> str:
    return os.path.join(root or schema_root(), MIGRATIONS_DIR)


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:60] or "change"


def escape(sql: str) -> str:
    return sql.replace("{", "{{").replace("}", "}}")


def unescape(sql: str) -> str:
    return sql.replace("{{", "{").replace("}}", "}")


def quoted(text: str) -> str:
    """`text` as a YAML double-quoted string. JSON's string form is one: it escapes
    quotes, backslashes and line breaks, so `: `, `#` or a leading `-` stay text."""
    return json.dumps(text, ensure_ascii=False)


@dataclass
class Sections:
    """The SQL of one migration, unescaped. `test` inherits development unless given."""
    up: dict[str, str]                     # environment -> SQL
    down: dict[str, str]
    query_settings: dict[str, dict] = field(default_factory=dict)


def _block(sql: str, indent: str = "    ") -> str:
    lines = sql.strip("\n").splitlines() or [""]
    return "|\n" + "\n".join(indent + ln if ln else "" for ln in lines)


def _section(sql_up: str, sql_down: str, settings: dict | None) -> str:
    out = f"  up: {_block(escape(sql_up))}\n  down: {_block(escape(sql_down))}\n"
    if settings:
        out += "  query_settings:\n" + "".join(f"    {k}: {v!r}\n" if isinstance(v, str) else f"    {k}: {v}\n"
                                               for k, v in settings.items())
    return out


def render(version: str, name: str, table: str, s: Sections) -> str:
    """The file text. `test` is an alias of development unless it has SQL of its own."""
    dev_up, dev_down = s.up.get("development", ""), s.down.get("development", "")
    text = (f'version: "{version}"\nname: {quoted(name)}\ntable: {quoted(table)}\n'
            f"development: &development\n{_section(dev_up, dev_down, s.query_settings.get('development'))}")
    if "test" in s.up and (s.up["test"] != dev_up or s.down.get("test") != dev_down):
        text += f"test:\n{_section(s.up['test'], s.down.get('test', ''), s.query_settings.get('test'))}"
    else:
        text += "test: *development\n"
    prod_up = s.up.get("production", dev_up)
    prod_down = s.down.get("production", dev_down)
    text += f"production:\n{_section(prod_up, prod_down, s.query_settings.get('production', s.query_settings.get('development')))}"
    return text


def file_name(version: str, name: str) -> str:
    return f"{version}_{slug(name)}.yml"


def write(version: str, name: str, table: str, s: Sections, root: str | None = None) -> str:
    """Write the file; returns its path relative to the clickhouse/ folder."""
    d = migrations_dir(root)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, file_name(version, name))
    if os.path.exists(path):
        raise FileExistsError(f"{path} already exists; versions are never reused")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(version, name, table, s))
    return os.path.relpath(path, root or schema_root()).replace(os.sep, "/")


def list_files(root: str | None = None) -> dict[str, str]:
    """version -> file name, in Houseplant's order."""
    d = migrations_dir(root)
    if not os.path.isdir(d):
        return {}
    return {f.split("_", 1)[0]: f for f in sorted(os.listdir(d)) if f.endswith(".yml")}


def read(version: str, root: str | None = None) -> str | None:
    f = list_files(root).get(version)
    if not f:
        return None
    with open(os.path.join(migrations_dir(root), f), encoding="utf-8") as fh:
        return fh.read()


# ------------------------------------------------------------------ validation

@dataclass
class Problem:
    level: str            # error | warning | info
    where: str            # environment/direction, or "file"
    message: str

    def as_dict(self) -> dict:
        return {"level": self.level, "where": self.where, "message": self.message}


def validate_text(text: str, file_version: str | None = None) -> list[Problem]:
    """Everything that can be checked without ClickHouse. A file that passes here is one
    Houseplant will read, format and split the way it was written."""
    problems: list[Problem] = []
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [Problem("error", "file", f"not valid YAML: {e}")]
    if not isinstance(doc, dict):
        return [Problem("error", "file", "not a mapping")]
    table = str(doc.get("table") or "").strip()
    if not table:
        problems.append(Problem("error", "file", "`table` is required by Houseplant (any object name will do)"))
    if file_version and str(doc.get("version", file_version)) != file_version:
        problems.append(Problem("warning", "file", "the `version` key differs from the file name; Houseplant uses the file name"))
    for env in ENVIRONMENTS:
        section = doc.get(env)
        if not isinstance(section, dict):
            problems.append(Problem("error", env, "section missing: Houseplant would skip this environment without recording it"))
            continue
        for direction in ("up", "down"):
            where = f"{env}.{direction}"
            raw = section.get(direction)
            if not raw or not str(raw).strip():
                problems.append(Problem("error", where,
                                        "empty: an empty `up` is never recorded; an empty `down` makes "
                                        "Houseplant roll back the previous migration instead (write SELECT 1 for a no-op)"))
                continue
            raw = str(raw)
            try:
                formatted = raw.format(table=table)
            except (KeyError, IndexError, ValueError) as e:
                problems.append(Problem("error", where,
                                        f"Houseplant's str.format fails ({type(e).__name__}: {e}); write literal braces doubled"))
                continue
            if formatted != unescape(raw).replace("{table}", table):
                problems.append(Problem("error", where, "does not round-trip through str.format"))
            sc = scan(formatted)
            for h in sc.hidden_semicolons:
                problems.append(Problem("error", where, f"`;` inside a string, identifier or comment: {h!r}"))
            if sc.has_comments:
                problems.append(Problem("error", where, "comments are not allowed: Houseplant sends a trailing comment as its own query"))
            for stmt in sc.statements:
                for w in idempotency_warnings(stmt):
                    problems.append(Problem("warning", where, f"{w} -- if a later statement fails, a re-run fails here: {stmt[:80]}"))
    return problems


def statements(text: str, environment: str, direction: str) -> list[str]:
    """The statements Houseplant would run, after formatting."""
    doc = yaml.safe_load(text)
    raw = str((doc.get(environment) or {}).get(direction) or "")
    return scan(raw.format(table=doc.get("table", ""))).statements


def check_syntax(ch, text: str) -> list[Problem]:
    """Parse every statement on a server with formatQuery(), which takes any statement and
    executes nothing. (The spec said EXPLAIN SYNTAX; it refuses ALTER, GRANT and the like
    with a syntax error, so a correct ALTER looked broken -- 19 Oct 2026.)"""
    out: list[Problem] = []
    for env in ENVIRONMENTS:
        for direction in ("up", "down"):
            try:
                stmts = statements(text, env, direction)
            except Exception:  # noqa: BLE001 -- already reported by validate_text
                continue
            for s in stmts:
                try:
                    ch.query("SELECT formatQuery({q:String})", {"q": s})
                except Exception as e:  # noqa: BLE001
                    msg = str(e).splitlines()[0][:300]
                    if re.search(r"SYNTAX_ERROR|Syntax error|Code: 62", msg):
                        out.append(Problem("error", f"{env}.{direction}", f"{msg} -- {s[:80]}"))
                    else:
                        out.append(Problem("info", f"{env}.{direction}",
                                           f"not checked on the server: {msg[:160]} -- {s[:80]}"))
    return out


def version_ok(version: str) -> bool:
    return bool(_VERSION.match(version))
