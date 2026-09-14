"""Measure row filters: a small, validated ClickHouse predicate.

Grammar (case-insensitive keywords):

    expr       := term (OR term)*
    term       := factor (AND factor)*
    factor     := NOT factor | '(' expr ')' | comparison
    comparison := ident op literal | ident IN '(' literal (',' literal)* ')'
    op         := = | != | <> | < | <= | > | >=
    literal    := number | 'string'
    ident      := bare [A-Za-z_][A-Za-z0-9_]*  or  "quoted name with spaces"

`validate` checks the syntax and that every identifier slugs to one of the fields
shared by the measure's event sources. `compile` emits the same predicate with
slugged identifiers, ready to be appended to a WHERE clause. Nothing in the input
reaches the SQL text except slugged identifiers ([a-z0-9_]), numeric literals and
single-quoted strings with quotes doubled -- the same safety argument as sql.py.
"""

import re

from app.metrics.sql import slug

_TOKEN_RE = re.compile(
    r"""\s*(?:
        (?P<num>-?\d+(?:\.\d+)?)
      | '(?P<str>(?:[^']|'')*)'
      | "(?P<qident>[^"]+)"
      | (?P<op><=|>=|!=|<>|=|<|>)
      | (?P<lp>\()
      | (?P<rp>\))
      | (?P<comma>,)
      | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
    )""",
    re.VERBOSE,
)
_KEYWORDS = {"AND", "OR", "NOT", "IN"}


class PredicateError(ValueError):
    """Raised for a filter that does not parse or references an unknown field."""


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m or m.end() == pos:
            raise PredicateError(f"unexpected character at position {pos}: {text[pos:pos + 10]!r}")
        pos = m.end()
        kind = m.lastgroup
        if kind == "word":
            w = m.group("word")
            if w.upper() in _KEYWORDS:
                tokens.append(("kw", w.upper()))
            else:
                tokens.append(("ident", w))
        elif kind == "qident":
            tokens.append(("ident", m.group("qident")))
        elif kind == "num":
            tokens.append(("num", m.group("num")))
        elif kind == "str":
            tokens.append(("str", m.group("str").replace("''", "'")))
        else:
            tokens.append((kind, m.group(kind)))
    return tokens


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]], allowed: set[str] | None):
        self.t = tokens
        self.i = 0
        self.allowed = allowed
        self.identifiers: list[str] = []

    def peek(self) -> tuple[str, str] | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, kind: str | None = None, value: str | None = None) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise PredicateError("unexpected end of filter")
        if kind and tok[0] != kind or value and tok[1] != value:
            raise PredicateError(f"unexpected {tok[1]!r}")
        self.i += 1
        return tok

    def parse(self) -> str:
        out = self.expr()
        if self.peek() is not None:
            raise PredicateError(f"unexpected {self.peek()[1]!r} after end of expression")
        return out

    def expr(self) -> str:
        parts = [self.term()]
        while self.peek() == ("kw", "OR"):
            self.take()
            parts.append(self.term())
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"

    def term(self) -> str:
        parts = [self.factor()]
        while self.peek() == ("kw", "AND"):
            self.take()
            parts.append(self.factor())
        return parts[0] if len(parts) == 1 else "(" + " AND ".join(parts) + ")"

    def factor(self) -> str:
        tok = self.peek()
        if tok == ("kw", "NOT"):
            self.take()
            return "NOT " + self.factor()
        if tok and tok[0] == "lp":
            self.take()
            inner = self.expr()
            self.take("rp")
            return "(" + inner + ")"
        return self.comparison()

    def ident(self) -> str:
        _, name = self.take("ident")
        s = slug(name)
        if not s:
            raise PredicateError(f"invalid field name {name!r}")
        if self.allowed is not None and s not in self.allowed:
            raise PredicateError(f"unknown field {name!r}; fields shared by the measure's event types: {sorted(self.allowed)}")
        self.identifiers.append(s)
        return s

    def literal(self) -> str:
        tok = self.peek()
        if tok is None:
            raise PredicateError("expected a value")
        if tok[0] == "num":
            self.take()
            return tok[1]
        if tok[0] == "str":
            self.take()
            return "'" + tok[1].replace("'", "''") + "'"
        raise PredicateError(f"expected a number or a quoted string, got {tok[1]!r}")

    def comparison(self) -> str:
        left = self.ident()
        tok = self.peek()
        if tok == ("kw", "IN"):
            self.take()
            self.take("lp")
            vals = [self.literal()]
            while self.peek() and self.peek()[0] == "comma":
                self.take()
                vals.append(self.literal())
            self.take("rp")
            return f"{left} IN ({', '.join(vals)})"
        if tok is None or tok[0] != "op":
            raise PredicateError(f"expected a comparison operator after {left!r}")
        _, op = self.take("op")
        if op == "<>":
            op = "!="
        return f"{left} {op} {self.literal()}"


def validate(filter_text: str, allowed_fields: set[str]) -> None:
    """Raise PredicateError unless `filter_text` is empty or a valid predicate over
    `allowed_fields` (slugged names)."""
    if not filter_text or not filter_text.strip():
        return
    _Parser(_tokenize(filter_text), allowed_fields).parse()


def compile_filter(filter_text: str) -> str:
    """Return the predicate as safe SQL text, or "" for an empty filter.
    Assumes `validate` passed at save time; still re-parses, so a stored value that
    somehow does not parse raises rather than reaching ClickHouse."""
    if not filter_text or not filter_text.strip():
        return ""
    return _Parser(_tokenize(filter_text), None).parse()
