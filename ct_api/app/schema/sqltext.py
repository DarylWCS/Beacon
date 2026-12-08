"""Small SQL text helpers for migration files: split on `;` the way a person means it,
find the `;` Houseplant would split on wrongly, strip comments.

Houseplant splits a section on every `;` (`sql.split(";")`), so a `;` inside a string,
a quoted identifier or a comment breaks the migration (plan P13). These helpers walk the
text once, knowing about '...', "...", `...`, -- and /* */.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Scan:
    statements: list[str]          # split on top-level `;`, stripped, comments kept
    hidden_semicolons: list[str]   # where a `;` sits inside a string, identifier or comment
    has_comments: bool


def scan(text: str) -> Scan:
    out, buf, hidden, comments = [], [], [], False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == c:
                    if j + 1 < n and text[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            chunk = text[i:j + 1]
            if ";" in chunk:
                hidden.append(chunk[:60])
            buf.append(chunk)
            i = j + 1
        elif text.startswith("--", i) or text.startswith("/*", i):
            comments = True
            if text.startswith("--", i):
                j = text.find("\n", i)
                j = n if j < 0 else j
            else:
                j = text.find("*/", i + 2)
                j = n if j < 0 else j + 2
            chunk = text[i:j]
            if ";" in chunk:
                hidden.append(chunk[:60])
            buf.append(chunk)
            i = j
        elif c == ";":
            out.append("".join(buf).strip())
            buf = []
            i += 1
        else:
            buf.append(c)
            i += 1
    out.append("".join(buf).strip())
    return Scan([s for s in out if s], hidden, comments)


def strip_comments(text: str) -> str:
    """Remove -- and /* */ comments outside strings, then blank lines."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "\n".join(ln.rstrip() for ln in "".join(out).splitlines() if ln.strip())


_IDEMPOTENT = [
    # Both spellings: CREATE OR REPLACE VIEW ..., and ClickHouse's own
    # CREATE ROW POLICY OR REPLACE name ON table, where the kind comes first.
    (re.compile(r"^CREATE\s+(?:(?:TABLE|DATABASE|VIEW|MATERIALIZED\s+VIEW|DICTIONARY|ROLE|USER"
                r"|QUOTA|SETTINGS\s+PROFILE|ROW\s+POLICY|FUNCTION)\s+)?OR\s+REPLACE\s+", re.I), None),
    (re.compile(r"^CREATE\s+(?:TABLE|DATABASE|VIEW|MATERIALIZED\s+VIEW|DICTIONARY|ROLE|USER|QUOTA|SETTINGS\s+PROFILE|ROW\s+POLICY|FUNCTION)\s+(?!IF\s+NOT\s+EXISTS)", re.I),
     "CREATE without IF NOT EXISTS / OR REPLACE"),
    (re.compile(r"\bADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)", re.I), "ADD COLUMN without IF NOT EXISTS"),
    (re.compile(r"\bDROP\s+COLUMN\s+(?!IF\s+EXISTS)", re.I), "DROP COLUMN without IF EXISTS"),
    (re.compile(r"^DROP\s+(?:TABLE|VIEW|DICTIONARY|DATABASE|ROLE|USER|QUOTA|SETTINGS\s+PROFILE|ROW\s+POLICY|FUNCTION)\s+(?!IF\s+EXISTS)", re.I),
     "DROP without IF EXISTS"),
]


def idempotency_warnings(statement: str) -> list[str]:
    """Houseplant records a migration only after every statement ran, so a failure half
    way leaves earlier statements applied and a re-run starts at the first again. A
    statement that cannot run twice is worth a warning."""
    s = statement.strip()
    if _IDEMPOTENT[0][0].match(s):
        return []
    return [msg for rx, msg in _IDEMPOTENT[1:] if rx.search(s)]
