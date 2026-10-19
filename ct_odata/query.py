"""System query options -> one ClickHouse SELECT, and result rows -> OData JSON values.

  SELECT <cols>, toString(<ordering col>) AS __k0 ...
  FROM <db>.<view>
  WHERE tenant_id = %(tenant)s AND (<filter>) AND (<keyset after the last row>)
  ORDER BY <$orderby>, <remaining key columns>   -- total, so no row repeats or goes missing
  LIMIT <page + 1> [OFFSET <$skip, first page only>]

Column names only ever come from the entity type; every value is a bind parameter.
The keyset condition is an expanded OR chain, not a tuple comparison: a tuple with a
NULL member compares as NULL and would silently drop rows. Nullable ordering columns
sort NULLS LAST in both directions.
"""

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from catalog import EntitySet, _unwrap
from errors import ODataError

SUPPORTED = {"$select", "$filter", "$orderby", "$top", "$skip", "$count", "$skiptoken", "$format"}
NOT_IMPLEMENTED = {"$expand", "$search", "$apply", "$compute", "$levels", "$batch", "$deltatoken"}
PREVIEW_MAX_TOP = 1000      # spec D8 exception: a first page this small needs no date window

_ORDER_ITEM = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)(?:\s+(asc|desc))?\s*$", re.IGNORECASE)


def bad(message: str) -> ODataError:
    return ODataError(400, "bad_request", message)


@dataclass
class Options:
    select: list[str] | None = None            # None = every property
    filter: str | None = None
    orderby: list[tuple[str, bool]] = field(default_factory=list)   # (column, descending)
    top: int | None = None
    skip: int = 0
    count: bool = False
    skiptoken: str | None = None
    ieee754: bool = False                      # Int64 / Decimal as strings

    def canonical(self) -> str:
        """The options a $skiptoken is bound to (everything but paging position)."""
        return "|".join([",".join(self.select or ["*"]), self.filter or "",
                         ",".join(f"{c} {'desc' if d else 'asc'}" for c, d in self.orderby),
                         str(self.top), str(self.skip), str(self.count)])

    @property
    def is_preview(self) -> bool:
        # A $skiptoken may continue a preview (a small maxpagesize): $top still bounds it.
        return self.top is not None and self.top <= PREVIEW_MAX_TOP and not self.skip


def _int(name: str, value: str) -> int:
    if not value.isdigit():
        raise bad(f"{name} must be a non-negative integer")
    return int(value)


def parse_options(params, accept: str = "") -> Options:
    """`params`: the query string as (name, value) pairs. Names are case-sensitive in
    OData 4.0; the $ is optional in 4.01, so `top` is read as `$top`."""
    o = Options()
    seen = set()
    for raw_name, value in params:
        name = raw_name if raw_name.startswith("$") else f"${raw_name}"
        if name not in SUPPORTED and name not in NOT_IMPLEMENTED:
            if raw_name.startswith("$"):
                raise bad(f"unknown system query option {raw_name}")
            continue                                   # custom query options are ignored
        if name in NOT_IMPLEMENTED:
            raise ODataError(501, "not_implemented", f"{name} is not supported by this service")
        if name in seen:
            raise bad(f"{name} is given twice")
        seen.add(name)
        if name == "$select":
            cols = [c.strip() for c in value.split(",") if c.strip()]
            o.select = None if cols == ["*"] or not cols else cols
        elif name == "$filter":
            o.filter = value
        elif name == "$orderby":
            for item in value.split(","):
                m = _ORDER_ITEM.match(item)
                if not m:
                    raise bad(f"cannot read $orderby item {item.strip()!r}")
                o.orderby.append((m.group(1), (m.group(2) or "").lower() == "desc"))
        elif name == "$top":
            o.top = _int(name, value)
        elif name == "$skip":
            o.skip = _int(name, value)
        elif name == "$count":
            if value.lower() not in ("true", "false"):
                raise bad("$count must be true or false")
            o.count = value.lower() == "true"
        elif name == "$skiptoken":
            o.skiptoken = value
        elif name == "$format":
            fmt = value.split(";")[0].strip().lower()
            if fmt not in ("json", "application/json"):
                raise ODataError(501, "not_implemented", "only $format=json is supported")
            o.ieee754 = o.ieee754 or "ieee754compatible=true" in value.lower().replace(" ", "")
    if "ieee754compatible=true" in accept.lower().replace(" ", ""):
        o.ieee754 = True
    return o


@dataclass
class Plan:
    sql: str
    params: dict
    out_cols: list[str]                  # properties returned, in order
    order_cols: list[tuple[str, bool]]   # full ordering (column, descending)


def _quote(name: str) -> str:
    return f"`{name}`"


def ordering(es: EntitySet, opts: Options) -> list[tuple[str, bool]]:
    cols = []
    for name, desc in opts.orderby:
        p = es.prop(name)
        if p is None:
            raise bad(f"{es.name} has no property {name!r} to order by")
        if name not in [c for c, _ in cols]:
            cols.append((name, desc))
    for k in es.key:
        if k not in [c for c, _ in cols]:
            cols.append((k, False))
    return cols


def _keyset(es: EntitySet, order: list[tuple[str, bool]], values: list[str | None],
            params: dict) -> str:
    """Rows strictly after `values` in `order`, NULLS LAST: a OR (=a AND (b OR (=b AND ...)))."""
    if len(values) != len(order):
        raise ODataError(400, "bad_token", "the $skiptoken does not match this query")
    expr = "0"
    for i in range(len(order) - 1, -1, -1):
        name, desc = order[i]
        prop = es.prop(name)
        col, typ = _quote(name), _unwrap(prop.ch_type)[0]
        v = values[i]
        if v is None:
            after, equal = "0", f"isNull({col})"          # nothing sorts after NULL; NULLs tie
        else:
            params[f"k{i}"] = v
            lit = f"CAST(%(k{i})s AS {typ})"
            cmp = "<" if desc else ">"
            after = f"ifNull({col} {cmp} {lit}, 0)" + (f" OR isNull({col})" if prop.nullable else "")
            equal = f"ifNull({col} = {lit}, 0)"
        expr = f"({after}) OR (({equal}) AND ({expr}))" if expr != "0" else f"({after})"
    return expr


def _render(prop, i: int) -> str:
    """Output column i. Rows are read by position, so a computed column gets a private
    alias: under its own name it would shadow the real column in WHERE and ORDER BY."""
    col = _quote(prop.name)
    if prop.edm == "Edm.DateTimeOffset":
        # The value as ClickHouse shows it (the column's zone, else the server's), marked Z;
        # for kv_ buckets that is the tenant's wall-clock (spec D15).
        return f"if(isNull({col}), NULL, concat(replaceOne(toString({col}), ' ', 'T'), 'Z')) AS `__o{i}`"
    return col


def build_select(es: EntitySet, opts: Options, *, db: str, tenant: int | None, page: int,
                 filter_sql: str = "", filter_params: dict | None = None,
                 after: list[str | None] | None = None, rows: int | None = None) -> Plan:
    out = opts.select or [p.name for p in es.props]
    for name in out:
        if es.prop(name) is None:
            raise bad(f"{es.name} has no property {name!r}")
    order = ordering(es, opts)
    params: dict = dict(filter_params or {})
    where = []
    if es.has_tenant and tenant is not None:
        params["tenant"] = tenant
        where.append("`tenant_id` = %(tenant)s")
    if filter_sql:
        where.append(f"({filter_sql})")
    if after is not None:
        # bracketed: the chain is an OR, and AND binds tighter
        where.append(f"({_keyset(es, order, after, params)})")
    select = [_render(es.prop(n), i) for i, n in enumerate(out)]
    select += [f"toString({_quote(c)}) AS `__k{i}`" for i, (c, _) in enumerate(order)]
    order_by = ", ".join(
        f"{_quote(c)} {'DESC' if d else 'ASC'}" + (" NULLS LAST" if es.prop(c).nullable else "")
        for c, d in order)
    sql = (f"SELECT {', '.join(select)} FROM {_quote(db)}.{_quote(es.name)}"
           + (f" WHERE {' AND '.join(where)}" if where else "")
           + f" ORDER BY {order_by} LIMIT {int(rows if rows is not None else page) + 1}"
           + (f" OFFSET {int(opts.skip)}" if opts.skip and after is None else ""))
    return Plan(sql, params, out, order)


def build_count(es: EntitySet, *, db: str, tenant: int | None, filter_sql: str = "",
                filter_params: dict | None = None) -> tuple[str, dict]:
    params: dict = dict(filter_params or {})
    where = []
    if es.has_tenant and tenant is not None:
        params["tenant"] = tenant
        where.append("`tenant_id` = %(tenant)s")
    if filter_sql:
        where.append(f"({filter_sql})")
    return (f"SELECT count() FROM {_quote(db)}.{_quote(es.name)}"
            + (f" WHERE {' AND '.join(where)}" if where else "")), params


def json_value(value, edm: str, ieee754: bool):
    """A ClickHouse value as OData JSON (spec "Metadata"; OData JSON format 7.1)."""
    if value is None:
        return None
    if edm == "Edm.Double":
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "INF" if value > 0 else "-INF"
        return value
    if edm == "Edm.Decimal":
        d = value if isinstance(value, Decimal) else Decimal(str(value))
        if ieee754:
            return format(d, "f")
        return int(d) if d == d.to_integral_value() else float(d)
    if edm == "Edm.Int64":
        return str(value) if ieee754 else int(value)
    if edm == "Edm.Date":
        return value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    if edm == "Edm.Guid":
        return str(value) if isinstance(value, UUID) else value
    if edm == "Edm.Boolean":
        return bool(value)
    return value
