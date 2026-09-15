"""Pure tier-1 SQL builder. Identifiers are validated against the dataset's
column allowlist; every value travels as a bind parameter — user input is
never interpolated into SQL text."""

RESERVED_PARAMS = {"from", "to", "columns", "order_by", "limit", "offset", "format"}


class QueryParamError(ValueError):
    pass


def _auto_sql(dataset, database: str, qp: dict[str, str], max_rows: int):
    col_names = [c for c, _ in dataset.columns]
    cols = col_names
    if "columns" in qp:
        cols = [c.strip() for c in qp["columns"].split(",") if c.strip()]
        if not cols:
            raise QueryParamError("columns must name at least one column")
        bad = [c for c in cols if c not in col_names]
        if bad:
            raise QueryParamError(f"unknown columns: {', '.join(bad)}")
    where, binds = [], {}
    if "from" in qp:
        where.append(f"{dataset.time_column} >= %(p_from)s")
        binds["p_from"] = qp["from"]
    if "to" in qp:
        where.append(f"{dataset.time_column} < %(p_to)s")
        binds["p_to"] = qp["to"]
    for k, v in qp.items():
        if k in RESERVED_PARAMS:
            continue
        if k not in col_names:
            raise QueryParamError(f"unknown filter column: {k}")
        where.append(f"{k} = %(f_{k})s")
        binds[f"f_{k}"] = v
    order_by = qp.get("order_by", dataset.time_column or col_names[0])
    if order_by not in col_names:
        raise QueryParamError(f"unknown order_by column: {order_by}")
    try:
        limit = min(int(qp.get("limit", max_rows)), max_rows)
        offset = int(qp.get("offset", 0))
    except ValueError:
        raise QueryParamError("limit/offset must be integers")
    if limit < 1:
        raise QueryParamError("limit must be positive")
    if offset < 0:
        raise QueryParamError("offset must be non-negative")
    sql = f"SELECT {', '.join(cols)} FROM {database}.{dataset.table}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {order_by} LIMIT {limit} OFFSET {offset}"
    return sql, binds


def _defined_sql(dataset, database: str, qp: dict[str, str], max_rows: int):
    binds = {}
    declared_param_names = {p["name"] for p in dataset.params}
    for p in dataset.params:
        name = p["name"]
        if name in qp:
            binds[name] = qp[name]
        elif p.get("default") is not None:
            binds[name] = p["default"]
        elif p.get("required"):
            raise QueryParamError(f"missing required parameter: {name}")
    # Reject unknown parameters
    reserved = {"limit", "offset", "format"}
    for k in qp:
        if k not in declared_param_names and k not in reserved:
            raise QueryParamError(f"unknown parameter: {k}")
    inner = dataset.sql_template.format(db=database)
    try:
        limit = min(int(qp.get("limit", max_rows)), max_rows)
        offset = int(qp.get("offset", 0))
    except ValueError:
        raise QueryParamError("limit/offset must be integers")
    if limit < 1:
        raise QueryParamError("limit must be positive")
    if offset < 0:
        raise QueryParamError("offset must be non-negative")
    return f"SELECT * FROM ({inner}) LIMIT {limit} OFFSET {offset}", binds


def build_dataset_sql(dataset, database: str, query_params: dict[str, str],
                      max_rows: int) -> tuple[str, dict]:
    if dataset.kind == "defined":
        return _defined_sql(dataset, database, query_params, max_rows)
    return _auto_sql(dataset, database, query_params, max_rows)
