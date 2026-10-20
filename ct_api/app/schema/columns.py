"""The column list of a CREATE TABLE statement, for the "only columns were added" rule
(plan Task 2.4). A small tokenizer, not a parser: it finds the parenthesised list after
the table name and splits it on top-level commas, minding quotes and nested brackets.
Anything it cannot read returns None, and the change falls back to "needs a rebuild".
"""
from __future__ import annotations

import re

_HEAD = re.compile(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\w.]+\s*\(", re.I)
_NOT_COLUMNS = re.compile(r"^(INDEX|PROJECTION|CONSTRAINT|PRIMARY\s+KEY)\b", re.I)


def _split_top(text: str) -> list[str]:
    parts, buf, depth, i, n = [], [], 0, 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            buf.append(text[i:j + 1])
            i = j + 1
            continue
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        if c == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(c)
        i += 1
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def table_columns(sql: str) -> list[tuple[str, str]] | None:
    """[(name, rest of the definition)] in order, or None if there is no readable list."""
    m = _HEAD.match(sql)
    if not m:
        return None
    i, depth, start = m.end(), 1, m.end()
    while i < len(sql) and depth:
        c = sql[i]
        if c in "'\"`":
            j = i + 1
            while j < len(sql) and sql[j] != c:
                j += 2 if sql[j] == "\\" else 1
            i = j + 1
            continue
        depth += {"(": 1, ")": -1}.get(c, 0)
        i += 1
    if depth:
        return None
    out = []
    for part in _split_top(sql[start:i - 1]):
        part = re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", part)).strip()
        if not part or _NOT_COLUMNS.match(part):
            continue
        m2 = re.match(r"^(`(?:[^`]|``)+`|\w+)\s+(.+)$", part)
        if not m2:
            return None
        out.append((m2.group(1).strip("`"), m2.group(2).strip()))
    return out
