"""$filter -> ClickHouse WHERE with bind parameters, and the date-window rule.

The supported subset (spec "Query options"):
  comparisons  eq ne gt ge lt le, in (...)
  logic        and or not, parentheses
  literals     'string' ('' escapes a quote), integer, decimal, true false null,
               2026-10-01, 2026-10-01T00:00:00Z (any offset), 13:45:00, GUIDs
  functions    startswith endswith contains tolower toupper trim length substring indexof
               year month day hour minute second date time now
  arithmetic   add sub mul div mod on numbers
Anything else is a 400 `bad_filter` naming the position. Column names are checked
against the entity type and every literal becomes a bind parameter (%(p1)s ...), so no
client text ever reaches the SQL. Date-time literals are wall-clock in the column's own
zone: compared with a kv_ bucket (tenant wall-clock) the offset is dropped, elsewhere the
literal is moved to UTC first (spec "Translation rules").

The window rule (spec D8): on a fact or detail set the filter must bound the set's date
column from below (ge/gt) and above (le/lt), or pin it (eq), in conjuncts at the top
level -- a bound under `or` or `not` limits nothing.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from catalog import _unwrap
from errors import ODataError

MAX_LENGTH = 8000
MAX_DEPTH = 64
MAX_IN_ITEMS = 1000


@dataclass
class Compiled:
    sql: str
    params: dict
    window_days: float | None      # span on the set's date column, None when not bounded


class FilterError(Exception):
    def __init__(self, message: str, pos: int):
        super().__init__(message)
        self.pos = pos


# --------------------------------------------------------------------------- lexer

_TOKENS = [
    ("ws", r"\s+"),
    ("guid", r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}(?![\w-])"),
    ("datetime", r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,12})?)?(?:Z|[+-]\d{2}:\d{2})"),
    ("date", r"\d{4}-\d{2}-\d{2}(?![\w:])"),
    ("time", r"\d{2}:\d{2}(?::\d{2}(?:\.\d{1,12})?)?(?![\w:])"),
    ("number", r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:[mMdDfFlL])?(?![\w.])"),
    ("string", r"'(?:[^']|'')*'"),
    ("lparen", r"\("),
    ("rparen", r"\)"),
    ("comma", r","),
    ("ident", r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*"),
]
_LEXER = re.compile("|".join(f"(?P<{n}>{p})" for n, p in _TOKENS))


@dataclass
class Tok:
    kind: str
    text: str
    pos: int


def lex(text: str) -> list[Tok]:
    out, pos = [], 0
    while pos < len(text):
        m = _LEXER.match(text, pos)
        if not m:
            raise FilterError(f"unexpected {text[pos:pos + 12]!r}", pos)
        if m.lastgroup != "ws":
            out.append(Tok(m.lastgroup, m.group(), pos))
        pos = m.end()
    out.append(Tok("end", "", pos))
    return out


# --------------------------------------------------------------------------- AST

@dataclass
class Node:
    pos: int


@dataclass
class Lit(Node):
    type: str          # string int decimal double bool null date datetime time guid
    value: object


@dataclass
class Col(Node):
    name: str


@dataclass
class Call(Node):
    name: str
    args: list


@dataclass
class Bin(Node):
    op: str            # eq ne gt ge lt le add sub mul div mod and or
    left: Node
    right: Node


@dataclass
class Not(Node):
    operand: Node


@dataclass
class In(Node):
    operand: Node
    items: list


COMPARISONS = {"eq": "=", "ne": "!=", "gt": ">", "ge": ">=", "lt": "<", "le": "<="}
ARITHMETIC = {"add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "%"}
_FLIP = {"gt": "lt", "ge": "le", "lt": "gt", "le": "ge", "eq": "eq", "ne": "ne"}


# --------------------------------------------------------------------------- parser

def _found(t: Tok) -> str:
    return repr(t.text) if t.text else "the end"


class Parser:
    def __init__(self, text: str):
        self.toks = lex(text)
        self.i = 0
        self.depth = 0

    @property
    def tok(self) -> Tok:
        return self.toks[self.i]

    def take(self, kind: str | None = None, word: str | None = None) -> Tok:
        t = self.tok
        if (kind and t.kind != kind) or (word and t.text != word):
            raise FilterError(f"expected {repr(word) if word else kind}, found {_found(t)}", t.pos)
        self.i += 1
        return t

    def word(self, *words: str) -> str | None:
        t = self.tok
        if t.kind == "ident" and t.text in words:
            self.i += 1
            return t.text
        return None

    def parse(self) -> Node:
        node = self.or_()
        if self.tok.kind != "end":
            raise FilterError(f"unexpected {_found(self.tok)}", self.tok.pos)
        return node

    def _deeper(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FilterError("the filter is nested too deeply", self.tok.pos)

    def _left_assoc(self, words: tuple[str, ...], operand) -> Node:
        node = operand()
        while True:
            pos = self.tok.pos
            op = self.word(*words)
            if not op:
                return node
            node = Bin(pos, op, node, operand())

    def or_(self) -> Node:
        return self._left_assoc(("or",), self.and_)

    def and_(self) -> Node:
        return self._left_assoc(("and",), self.not_)

    def not_(self) -> Node:
        pos = self.tok.pos
        if self.word("not"):
            self._deeper()
            node = Not(pos, self.not_())
            self.depth -= 1
            return node
        return self.comparison()

    def comparison(self) -> Node:
        node = self.additive()
        pos = self.tok.pos
        op = self.word(*COMPARISONS)
        if op:
            return Bin(pos, op, node, self.additive())
        if self.word("in"):
            self.take("lparen", "(")
            items = [self.additive()]
            while self.tok.kind == "comma":
                self.take()
                items.append(self.additive())
                if len(items) > MAX_IN_ITEMS:
                    raise FilterError(f"in (...) takes at most {MAX_IN_ITEMS} values", pos)
            self.take("rparen", ")")
            return In(pos, node, items)
        return node

    def additive(self) -> Node:
        return self._left_assoc(("add", "sub"), self.multiplicative)

    def multiplicative(self) -> Node:
        return self._left_assoc(("mul", "div", "mod"), self.primary)

    def primary(self) -> Node:
        t = self.tok
        if t.kind == "lparen":
            self.take()
            self._deeper()
            node = self.or_()
            self.depth -= 1
            self.take("rparen", ")")
            return node
        if t.kind == "string":
            self.take()
            return Lit(t.pos, "string", t.text[1:-1].replace("''", "'"))
        if t.kind == "number":
            self.take()
            return _number(t)
        if t.kind == "date":
            self.take()
            try:
                return Lit(t.pos, "date", date.fromisoformat(t.text))
            except ValueError:
                raise FilterError(f"{t.text} is not a date", t.pos)
        if t.kind == "datetime":
            self.take()
            return Lit(t.pos, "datetime", _datetime(t))
        if t.kind == "time":
            self.take()
            hms = (t.text.split(".")[0] + ":00")[:8] if t.text.count(":") == 1 else t.text.split(".")[0]
            return Lit(t.pos, "time", hms)
        if t.kind == "guid":
            self.take()
            return Lit(t.pos, "guid", t.text.lower())
        if t.kind == "ident":
            self.take()
            if t.text in ("true", "false"):
                return Lit(t.pos, "bool", t.text == "true")
            if t.text == "null":
                return Lit(t.pos, "null", None)
            if self.tok.kind == "lparen":
                self.take()
                self._deeper()
                args = []
                if self.tok.kind != "rparen":
                    args.append(self.or_())
                    while self.tok.kind == "comma":
                        self.take()
                        args.append(self.or_())
                self.take("rparen", ")")
                self.depth -= 1
                return Call(t.pos, t.text, args)
            return Col(t.pos, t.text)
        raise FilterError(f"expected a value, found {_found(t)}", t.pos)


def _number(t: Tok) -> Lit:
    text = t.text.rstrip("mMdDfFlL")
    try:
        if re.fullmatch(r"-?\d+", text):
            return Lit(t.pos, "int", int(text))
        if "e" in text.lower():
            return Lit(t.pos, "double", float(text))
        return Lit(t.pos, "decimal", Decimal(text))
    except (ValueError, InvalidOperation):
        raise FilterError(f"{t.text} is not a number", t.pos)


def _datetime(t: Tok) -> datetime:
    text = t.text.replace("Z", "+00:00")
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}[+-]", text):        # no seconds
        text = text[:16] + ":00" + text[16:]
    frac = re.search(r"\.(\d+)", text)
    if frac and len(frac.group(1)) > 6:                                 # Python keeps microseconds
        text = text.replace(frac.group(0), "." + frac.group(1)[:6])
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise FilterError(f"{t.text} is not a date-time", t.pos)


# --------------------------------------------------------------------------- translator

_EDM_TYPES = {"Edm.String": "string", "Edm.Int32": "int", "Edm.Int64": "int",
              "Edm.Decimal": "decimal", "Edm.Double": "double", "Edm.Boolean": "bool",
              "Edm.Date": "date", "Edm.DateTimeOffset": "datetime", "Edm.Guid": "guid"}
_NUMERIC = {"int", "decimal", "double"}
_TEMPORAL = {"date", "datetime"}

# name -> (argument types, result type, SQL template); "s" string, "n" number, "t" temporal
_FUNCTIONS = {
    "contains":   (("s", "s"), "bool", "positionUTF8({0}, {1}) > 0"),
    "startswith": (("s", "s"), "bool", "startsWith({0}, {1})"),
    "endswith":   (("s", "s"), "bool", "endsWith({0}, {1})"),
    "tolower":    (("s",), "string", "lowerUTF8({0})"),
    "toupper":    (("s",), "string", "upperUTF8({0})"),
    "trim":       (("s",), "string", "trimBoth({0})"),
    "length":     (("s",), "int", "lengthUTF8({0})"),
    "indexof":    (("s", "s"), "int", "(toInt64(positionUTF8({0}, {1})) - 1)"),
    "year":       (("t",), "int", "toYear({0})"),
    "month":      (("t",), "int", "toMonth({0})"),
    "day":        (("t",), "int", "toDayOfMonth({0})"),
    "hour":       (("t",), "int", "toHour({0})"),
    "minute":     (("t",), "int", "toMinute({0})"),
    "second":     (("t",), "int", "toSecond({0})"),
    "date":       (("t",), "date", "toDate({0})"),
    "time":       (("t",), "time", "formatDateTime({0}, '%H:%i:%S')"),
}


@dataclass
class Typed:
    sql: str
    type: str
    nullable: bool = False
    col: str | None = None      # the column, when the expression is a bare column


class Translator:
    def __init__(self, es, *, wallclock: bool, tenant_tz: str):
        self.es = es
        self.wallclock = wallclock
        self.tenant_tz = tenant_tz
        self.params: dict = {}

    def bind(self, value) -> str:
        name = f"p{len(self.params) + 1}"
        self.params[name] = value
        return f"%({name})s"

    def column_type(self, name: str) -> tuple[str, str]:
        """(filter type, ClickHouse type without Nullable/LowCardinality)."""
        p = self.es.prop(name)
        return _EDM_TYPES[p.edm], _unwrap(p.ch_type)[0]

    # -- literals, typed by what they are compared with --------------------------------

    def literal(self, lit: Lit, against: Typed | None) -> Typed:
        if lit.type == "string":
            return Typed(self.bind(lit.value), "string")
        if lit.type in ("int", "decimal", "double"):
            return Typed(self.bind(lit.value), lit.type)
        if lit.type == "bool":
            return Typed("true" if lit.value else "false", "bool")
        if lit.type == "guid":
            return Typed(f"toUUID({self.bind(lit.value)})", "guid")
        if lit.type == "time":
            return Typed(self.bind(lit.value), "time")
        if lit.type == "date":
            if against is not None and against.type == "datetime":
                return self._datetime(datetime.combine(lit.value, datetime.min.time()), against, local=True)
            return Typed(f"toDate({self.bind(lit.value.isoformat())})", "date")
        if lit.type == "datetime":
            return self._datetime(lit.value, against, local=False)
        raise FilterError("null can only be compared with eq or ne", lit.pos)

    def _datetime(self, value: datetime, against: Typed | None, *, local: bool) -> Typed:
        if value.tzinfo is not None:
            if self.wallclock and against is not None and against.col == "bucket":
                value = value.replace(tzinfo=None)                    # tenant wall-clock (D15)
            else:
                value = value.astimezone(timezone.utc).replace(tzinfo=None)
        text = value.isoformat(sep=" ", timespec="microseconds")
        zone = ""
        if against is not None and against.col:
            m = re.search(r"'([^']+)'\)$", self.column_type(against.col)[1])
            zone = f", '{m.group(1)}'" if m else ""
        return Typed(f"toDateTime64({self.bind(text)}, 6{zone})", "datetime")

    # -- expressions ---------------------------------------------------------------------

    def expr(self, node: Node, against: Typed | None = None) -> Typed:
        if isinstance(node, Col):
            if self.es.prop(node.name) is None:
                raise FilterError(f"{self.es.name} has no property {node.name!r}", node.pos)
            ftype, _ = self.column_type(node.name)
            return Typed(f"`{node.name}`", ftype, self.es.prop(node.name).nullable, node.name)
        if isinstance(node, Lit):
            return self.literal(node, against)
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, Not):
            inner = self.expr(node.operand)
            self.need(inner, "bool", node.pos, "not")
            return Typed(f"NOT ({inner.sql})", "bool")
        if isinstance(node, In):
            return self.in_(node)
        if isinstance(node, Bin):
            if node.op in ("and", "or"):
                left, right = self.expr(node.left), self.expr(node.right)
                self.need(left, "bool", node.pos, node.op)
                self.need(right, "bool", node.pos, node.op)
                return Typed(f"({left.sql}) {node.op.upper()} ({right.sql})", "bool")
            if node.op in COMPARISONS:
                return self.compare(node)
            return self.arithmetic(node)
        raise FilterError("cannot read this expression", node.pos)

    @staticmethod
    def need(t: Typed, want: str, pos: int, where: str):
        if t.type != want:
            raise FilterError(f"{where} needs a {want} expression, not {t.type}", pos)

    def _pair(self, a: Node, b: Node) -> tuple[Typed, Typed]:
        """Translate both sides; a literal takes its type from the other side."""
        if isinstance(a, Lit) and not isinstance(b, Lit):
            right = self.expr(b)
            return self.expr(a, against=right), right
        left = self.expr(a)
        return left, self.expr(b, against=left)

    def compare(self, node: Bin) -> Typed:
        for side, other in ((node.left, node.right), (node.right, node.left)):
            if isinstance(side, Lit) and side.type == "null":
                if node.op not in ("eq", "ne"):
                    raise FilterError("null can only be compared with eq or ne", side.pos)
                t = self.expr(other)
                return Typed(f"{'isNull' if node.op == 'eq' else 'isNotNull'}({t.sql})", "bool")
        left, right = self._pair(node.left, node.right)
        if not _comparable(left.type, right.type):
            raise FilterError(f"cannot compare {left.type} with {right.type}", node.pos)
        return Typed(f"{left.sql} {COMPARISONS[node.op]} {right.sql}", "bool")

    def in_(self, node: In) -> Typed:
        operand = self.expr(node.operand)
        items = []
        for item in node.items:
            if not isinstance(item, Lit) or item.type == "null":
                raise FilterError("in (...) takes literal values only", item.pos)
            t = self.expr(item, against=operand)
            if not _comparable(operand.type, t.type):
                raise FilterError(f"cannot compare {operand.type} with {t.type}", item.pos)
            items.append(t.sql)
        return Typed(f"{operand.sql} IN ({', '.join(items)})", "bool")

    def arithmetic(self, node: Bin) -> Typed:
        left, right = self._pair(node.left, node.right)
        for t in (left, right):
            if t.type not in _NUMERIC:
                raise FilterError(f"{node.op} works on numbers, not {t.type}", node.pos)
        if node.op == "div" and left.type == right.type == "int":
            return Typed(f"intDiv({left.sql}, {right.sql})", "int")
        if node.op == "mod":
            return Typed(f"modulo({left.sql}, {right.sql})", "int" if left.type == right.type == "int" else "decimal")
        result = "double" if "double" in (left.type, right.type) else (
            "decimal" if "decimal" in (left.type, right.type) or node.op == "div" else "int")
        return Typed(f"({left.sql} {ARITHMETIC[node.op]} {right.sql})", result)

    def call(self, node: Call) -> Typed:
        if node.name == "now":
            if node.args:
                raise FilterError("now() takes no arguments", node.pos)
            if self.wallclock:   # kv_ buckets are tenant wall-clock: now() as the tenant's clock reads
                return Typed(f"toDateTime64(toString(now64(6, {self.bind(self.tenant_tz)})), 6)", "datetime")
            return Typed("now64(6, 'UTC')", "datetime")
        if node.name == "substring":
            if len(node.args) not in (2, 3):
                raise FilterError("substring takes 2 or 3 arguments", node.pos)
            args = [self.expr(a) for a in node.args]
            self.need(args[0], "string", node.pos, "substring")
            for a in args[1:]:
                self.need(a, "int", node.pos, "substring")
            tail = f", {args[2].sql}" if len(args) == 3 else ""
            # OData counts from 0, ClickHouse from 1
            return Typed(f"substringUTF8({args[0].sql}, {args[1].sql} + 1{tail})", "string")
        spec = _FUNCTIONS.get(node.name)
        if spec is None:
            raise FilterError(f"unknown function {node.name!r}", node.pos)
        kinds, result, template = spec
        if len(node.args) != len(kinds):
            raise FilterError(f"{node.name} takes {len(kinds)} argument(s)", node.pos)
        args = [self.expr(a) for a in node.args]
        for a, kind in zip(args, kinds):
            ok = (a.type == "string" if kind == "s" else a.type in _NUMERIC if kind == "n"
                  else a.type in _TEMPORAL)
            if not ok:
                raise FilterError(f"{node.name} cannot take a {a.type} argument", node.pos)
        return Typed(template.format(*(a.sql for a in args)), result)


def _comparable(a: str, b: str) -> bool:
    if a == b:
        return True
    if a in _NUMERIC and b in _NUMERIC:
        return True
    if a in _TEMPORAL and b in _TEMPORAL:
        return True
    return {a, b} == {"guid", "string"}


# --------------------------------------------------------------------------- window

def _conjuncts(node: Node) -> list[Node]:
    if isinstance(node, Bin) and node.op == "and":
        return _conjuncts(node.left) + _conjuncts(node.right)
    return [node]


def window_days(ast: Node, column: str | None, is_date: bool) -> float | None:
    """Days the top-level conjuncts allow `column` to span, or None if not bounded both ways."""
    if column is None:
        return None
    lows, highs = [], []
    for c in _conjuncts(ast):
        if not (isinstance(c, Bin) and c.op in ("eq", "gt", "ge", "lt", "le")):
            continue
        if isinstance(c.left, Col) and c.left.name == column and isinstance(c.right, Lit):
            op, lit = c.op, c.right
        elif isinstance(c.right, Col) and c.right.name == column and isinstance(c.left, Lit):
            op, lit = _FLIP[c.op], c.left
        else:
            continue
        if lit.type == "date":
            value = datetime.combine(lit.value, datetime.min.time())
        elif lit.type == "datetime":
            value = lit.value.astimezone(timezone.utc).replace(tzinfo=None) if lit.value.tzinfo else lit.value
        else:
            continue
        # An inclusive upper bound on a Date column covers that whole day.
        inclusive_day = timedelta(days=1) if is_date and op in ("le", "eq") else timedelta(0)
        if op in ("ge", "gt", "eq"):
            lows.append(value)
        if op in ("le", "lt", "eq"):
            highs.append(value + inclusive_day)
    if not lows or not highs:
        return None
    return max(0.0, (min(highs) - max(lows)).total_seconds() / 86400)


# --------------------------------------------------------------------------- entry

def parse(text: str) -> Node:
    if len(text) > MAX_LENGTH:
        raise ODataError(400, "bad_filter", f"the $filter is longer than {MAX_LENGTH} characters")
    try:
        return Parser(text).parse()
    except FilterError as e:
        raise ODataError(400, "bad_filter", f"{e} (at position {e.pos} of $filter)")


def compile_filter(es, text: str, *, wallclock: bool = False, tenant_tz: str = "UTC") -> Compiled:
    ast = parse(text)
    tr = Translator(es, wallclock=wallclock, tenant_tz=tenant_tz)
    try:
        result = tr.expr(ast)
        if result.type != "bool":
            raise FilterError("the $filter must be a true/false condition", 0)
    except FilterError as e:
        raise ODataError(400, "bad_filter", f"{e} (at position {e.pos} of $filter)")
    span = None
    if es.date_column:
        prop = es.prop(es.date_column)
        span = window_days(ast, es.date_column, prop is not None and prop.edm == "Edm.Date")
    return Compiled(result.sql, tr.params, span)
