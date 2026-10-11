"""Validate model-authored SQL before it reaches ClickHouse.

Pure: no I/O, no database access. This is the *first* line of defence; the read-only
`ct_ai` ClickHouse user (clickhouse/access/ct_ai_user.sql) is the second. Neither is
trusted alone.

The guard rejects rather than sanitises -- a statement that looks wrong is refused with
a message written for the model to act on, never rewritten into something safe. The one
exception is the LIMIT clamp, which only ever lowers a bound.

Order matters and is load-bearing:

  1. comments are stripped *before* any keyword test  (else `SEL/**/ECT` slips through)
  2. string literals and quoted identifiers are blanked *before* any keyword test
     (else `WHERE comment = 'system outage'` is a false reject)
  3. everything else runs against that blanked text, so positions still line up

Being slightly over-strict here is fine; the model gets a clear message and retries.
Being under-strict is not: this function is what stands between a generated string and
the warehouse.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_MAX_LIMIT = 200


class SqlNotAllowed(ValueError):
    """Raised with a message intended for the model, not the end user."""


@dataclass(frozen=True)
class SafeSql:
    sql: str                    # the statement to actually run (LIMIT applied)
    tables: tuple[str, ...]     # fully-qualified db.table referenced, lowercased, sorted


# Metadata tables the assistant may read. Everything else under system.* is refused.
# In practice describe_table reads the catalogue in Postgres, so this is a narrow escape
# hatch for "what columns does X have" rather than a routine path.
ALLOWED_SYSTEM = frozenset({"system.tables", "system.columns", "system.parts"})

# Statement verbs and privileged commands. Matched with word boundaries against the
# blanked text, so a column called `update_serial` or `is_deleted` is unaffected.
_BANNED_WORDS = (
    "insert", "alter", "drop", "create", "truncate", "rename", "attach", "detach",
    "optimize", "kill", "grant", "revoke", "use", "delete", "update", "exchange",
    "move", "freeze", "fetch", "replace",
)

# Table functions that reach outside the server (network, filesystem, other databases).
_TABLE_FUNCTIONS = (
    "url", "file", "s3", "s3cluster", "remote", "remotesecure", "mysql", "postgresql",
    "jdbc", "odbc", "hdfs", "executable", "cluster", "clusterallreplicas", "azureblobstorage",
    "deltalake", "hudi", "iceberg", "redis", "mongodb", "sqlite", "input", "gcs",
)

_CTE_RE = re.compile(r"(?:\bwith\b|,)\s*([a-z_][a-z0-9_]*)\s+as\s*\(", re.I)
_QUALIFIED_RE = re.compile(r"([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)", re.I)
_FROM_JOIN_RE = re.compile(r"\b(from|join)\b", re.I)
_ARRAY_JOIN_RE = re.compile(r"\barray\s+join\b", re.I)


def _strip_comments(sql: str) -> str:
    """Remove -- line comments and /* */ blocks, preserving overall shape.

    Runs before every other check: a keyword test applied to un-stripped text can be
    defeated by splitting the verb with a comment.
    """
    out = []
    i, n = 0, len(sql)
    in_s = in_d = in_b = False
    while i < n:
        c = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if not (in_s or in_d or in_b):
            if c == "-" and nxt == "-":
                while i < n and sql[i] != "\n":
                    i += 1
                out.append(" ")
                continue
            if c == "/" and nxt == "*":
                i += 2
                while i < n and not (sql[i] == "*" and i + 1 < n and sql[i + 1] == "/"):
                    i += 1
                i += 2
                out.append(" ")
                continue
        if c == "'" and not (in_d or in_b):
            in_s = not in_s
        elif c == '"' and not (in_s or in_b):
            in_d = not in_d
        elif c == "`" and not (in_s or in_d):
            in_b = not in_b
        out.append(c)
        i += 1
    return "".join(out)


# A ClickHouse query parameter, {name:Type}: a bound value, never SQL. Only this exact
# shape is blanked, so anything else in braces (a map literal) is still inspected.
_PLACEHOLDER_RE = re.compile(r"\{\s*[A-Za-z_][A-Za-z0-9_]*\s*:\s*[A-Za-z][A-Za-z0-9_]*(?:\([A-Za-z0-9_, ()']*\))?\s*\}")


def _blank_literals(sql: str) -> str:
    """Replace the contents of string literals, quoted identifiers and {name:Type} query
    parameters with spaces.

    Length is preserved so offsets into the blanked text match the real text. Every
    pattern check below runs against the result, which is what stops a value like
    'system failure -- drop shipment' from tripping the keyword scan, and a parameter
    called {from:DateTime} from reading as a FROM clause.
    """
    out = list(sql)
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in ("'", '"', "`"):
            quote = c
            j = i + 1
            while j < n:
                if sql[j] == quote:
                    # '' inside a single-quoted literal is an escaped quote
                    if quote == "'" and j + 1 < n and sql[j + 1] == "'":
                        out[j] = out[j + 1] = " "
                        j += 2
                        continue
                    break
                if sql[j] == "\\" and quote == "'" and j + 1 < n:
                    out[j] = out[j + 1] = " "
                    j += 2
                    continue
                out[j] = " "
                j += 1
            i = j + 1
            continue
        if c == "{":
            m = _PLACEHOLDER_RE.match(sql, i)
            if m:
                for k in range(i + 1, m.end() - 1):
                    out[k] = " "
                i = m.end()
                continue
        i += 1
    return "".join(out)


def _depth_map(text: str) -> list[int]:
    """Parenthesis depth at each character position (of the blanked text)."""
    depths, d = [], 0
    for c in text:
        if c == "(":
            depths.append(d)
            d += 1
        elif c == ")":
            d -= 1
            depths.append(d)
        else:
            depths.append(d)
    return depths


def _find_outer_limit(blank: str) -> tuple[int, int, int] | None:
    """Locate a top-level row LIMIT. Returns (start, end, value) of the number, or None.

    `LIMIT n BY expr` is not a row limit -- it caps rows *per group* and a statement can
    carry one while still returning everything. Treated as absent so an outer LIMIT is
    still appended.
    """
    depths = _depth_map(blank)
    found = None
    for m in re.finditer(r"\blimit\b", blank, re.I):
        if depths[m.start()] != 0:
            continue
        tail = blank[m.end():]
        num = re.match(r"\s*(\d+)\s*", tail)
        if not num:
            continue
        after = tail[num.end():]
        if re.match(r"by\b", after, re.I):
            continue                      # LIMIT n BY -- not a row cap
        if after.startswith(","):         # LIMIT offset, count -> clamp the count
            second = re.match(r",\s*(\d+)", after)
            if not second:
                continue
            s = m.end() + num.end() + second.start(1)
            found = (s, s + len(second.group(1)), int(second.group(1)))
            continue
        s = m.end() + num.start(1)
        found = (s, s + len(num.group(1)), int(num.group(1)))
    return found


def _near_matches(name: str, known: set[str], k: int = 3) -> list[str]:
    """Cheap suggestions for an unknown table: shared trigrams, then alphabetical."""
    def trigrams(s: str) -> set[str]:
        return {s[i:i + 3] for i in range(max(len(s) - 2, 1))}
    t = trigrams(name)
    scored = sorted(((len(t & trigrams(c)), c) for c in known), key=lambda x: (-x[0], x[1]))
    return [c for score, c in scored[:k] if score > 0]


def validate_sql(sql: str, known_tables: set[str], max_limit: int = _MAX_LIMIT) -> SafeSql:
    """Return a SafeSql, or raise SqlNotAllowed with a message the model can act on.

    `known_tables` is the set of non-hidden `db.table` names from the catalogue, lowercased.
    """
    if not sql or not sql.strip():
        raise SqlNotAllowed("The query is empty.")

    text = _strip_comments(sql).strip()
    text = re.sub(r"\s+", " ", text).strip()
    if text.endswith(";"):
        text = text[:-1].rstrip()
    if not text:
        raise SqlNotAllowed("The query is empty once comments are removed.")

    blank = _blank_literals(text)

    # --- one statement only -------------------------------------------------
    if ";" in blank:
        raise SqlNotAllowed(
            "Only a single statement is allowed. Remove the ';' and send one SELECT."
        )

    # --- must be a read ------------------------------------------------------
    if not re.match(r"\s*(select|with)\b", blank, re.I):
        raise SqlNotAllowed(
            "Only SELECT (or WITH ... SELECT) is allowed. This endpoint is read-only."
        )

    # --- banned verbs --------------------------------------------------------
    for word in _BANNED_WORDS:
        if re.search(rf"\b{word}\b", blank, re.I):
            raise SqlNotAllowed(
                f"'{word.upper()}' is not allowed -- this endpoint is read-only. "
                f"Rewrite the request as a SELECT."
            )

    # --- output redirection and settings ------------------------------------
    if re.search(r"\binto\s+outfile\b", blank, re.I):
        raise SqlNotAllowed("INTO OUTFILE is not allowed.")
    if re.search(r"\bformat\s+\w+\s*$", blank, re.I):
        raise SqlNotAllowed(
            "A FORMAT clause is not allowed; results are returned as rows. Remove it."
        )
    if re.search(r"\bsettings\s+\w+\s*=", blank, re.I):
        raise SqlNotAllowed(
            "A SETTINGS clause is not allowed. The query runs under fixed server limits."
        )

    # --- table functions reaching outside the server -------------------------
    for fn in _TABLE_FUNCTIONS:
        if re.search(rf"\b{fn}\s*\(", blank, re.I):
            raise SqlNotAllowed(
                f"The table function {fn}() is not allowed. Query the catalogued "
                f"ClickHouse tables directly."
            )

    # --- collect references ---------------------------------------------------
    ctes = {m.group(1).lower() for m in _CTE_RE.finditer(blank)}
    array_join_spans = [m.span() for m in _ARRAY_JOIN_RE.finditer(blank)]

    referenced: set[str] = set()
    for m in _FROM_JOIN_RE.finditer(blank):
        # ARRAY JOIN takes an expression, not a table
        if any(s <= m.start() < e for s, e in array_join_spans):
            continue
        rest = blank[m.end():].lstrip()
        if rest.startswith("("):
            continue                                    # subquery
        q = _QUALIFIED_RE.match(rest)
        if q:
            referenced.add(f"{q.group(1).lower()}.{q.group(2).lower()}")
            continue
        word = re.match(r"([a-z_][a-z0-9_]*)", rest, re.I)
        if word and word.group(1).lower() in ctes:
            continue                                    # a CTE defined in this statement
        name = word.group(1) if word else rest[:24]
        raise SqlNotAllowed(
            f"Table '{name}' is not database-qualified. Write <database>.<table>, "
            f"for example ct_master.v_scwt_task."
        )

    # --- system.* allowlist ---------------------------------------------------
    for m in re.finditer(r"\bsystem\.([a-z_][a-z0-9_]*)", blank, re.I):
        full = f"system.{m.group(1).lower()}"
        if full not in ALLOWED_SYSTEM:
            raise SqlNotAllowed(
                f"{full} is not readable. Allowed system tables: "
                f"{', '.join(sorted(ALLOWED_SYSTEM))}."
            )

    # --- every table must be catalogued --------------------------------------
    known = {t.lower() for t in known_tables}
    for ref in sorted(referenced):
        if ref in known or ref in ALLOWED_SYSTEM:
            continue
        hint = _near_matches(ref.split(".")[-1], known)
        suffix = f" Did you mean: {', '.join(hint)}?" if hint else ""
        raise SqlNotAllowed(f"Unknown table '{ref}'.{suffix}")

    # --- row limit ------------------------------------------------------------
    outer = _find_outer_limit(blank)
    if outer is None:
        text = f"{text} LIMIT {max_limit}"
    else:
        start, end, value = outer
        if value > max_limit:
            text = text[:start] + str(max_limit) + text[end:]

    return SafeSql(sql=text, tables=tuple(sorted(referenced)))
