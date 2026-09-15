"""Parse-level guard for the tier-2 SQL endpoint.

Defense in depth: this validator is the first layer; the read-only ClickHouse
user (readonly=1 + quotas) is the second. The validator must fail closed --
anything it cannot positively verify is rejected.
"""

import sqlglot
from sqlglot import exp


class SqlValidationError(ValueError):
    pass


BLOCKED_SCHEMAS = {"system", "information_schema"}
# ClickHouse table functions that reach outside the database. These are only
# checked when the function is used as a table source (FROM/JOIN) -- see the
# isinstance(node.parent, exp.Table) guard below -- so a legitimate column
# expression that happens to share a name (e.g. an aliased `numbers` column)
# is never rejected.
BLOCKED_TABLE_FUNCS = {
    "url", "file", "remote", "remotesecure", "s3", "s3cluster", "hdfs",
    "azureblobstorage", "mysql", "postgresql", "jdbc", "odbc", "mongodb",
    "executable", "input", "merge", "cluster", "clusterallreplicas",
    "generaterandom", "numbers", "zeros",
}


def validate_sql(sql: str, allowed_tables: set[str], max_rows: int, database: str) -> str:
    if not sql or not sql.strip():
        raise SqlValidationError("empty query")
    try:
        statements = sqlglot.parse(sql, dialect="clickhouse")
    except sqlglot.errors.ParseError as e:
        raise SqlValidationError(f"parse error: {e}")
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SqlValidationError("exactly one statement is allowed")
    stmt = statements[0]
    if not isinstance(stmt, exp.Select):
        raise SqlValidationError("only SELECT statements are allowed")
    if stmt.args.get("settings"):
        raise SqlValidationError("SETTINGS clause is not allowed")
    if stmt.args.get("into"):
        raise SqlValidationError("INTO OUTFILE is not allowed")

    for node in stmt.walk():
        # SETTINGS can appear on nested SELECTs too (subqueries), not just the
        # root -- the root-level check above alone is bypassable.
        if isinstance(node, exp.Select) and node.args.get("settings"):
            raise SqlValidationError("SETTINGS clause is not allowed")
        if isinstance(node, exp.Table):
            schema = (node.db or "").lower()
            name = (node.name or "").lower()
            if schema in BLOCKED_SCHEMAS:
                raise SqlValidationError(f"access to {schema}.* is not allowed")
            if schema and schema != database.lower():
                raise SqlValidationError(
                    f"database {schema!r} is not allowed; use {database!r} or omit the qualifier")
            if name not in allowed_tables:
                raise SqlValidationError(f"table {name!r} is not in your allowed datasets")
        if isinstance(node, (exp.Anonymous, exp.Func)) and isinstance(node.parent, exp.Table):
            fname = (node.name or node.sql_name() or "").lower()
            if fname in BLOCKED_TABLE_FUNCS:
                raise SqlValidationError(f"function {fname!r} is not allowed")

    limit = stmt.args.get("limit")
    if limit is not None and limit.args.get("expressions"):
        # "LIMIT n BY col" caps rows *per group*, not total -- n can be well
        # under max_rows while the query still returns n * distinct(col)
        # rows overall. We can't positively verify a total-row bound here,
        # so fail closed rather than silently rewriting the query's meaning.
        raise SqlValidationError("LIMIT ... BY is not supported")
    if limit is None:
        stmt = stmt.limit(max_rows)
    else:
        try:
            current = int(limit.expression.this)
        except (TypeError, ValueError, AttributeError):
            raise SqlValidationError("LIMIT must be a plain integer")
        if current > max_rows:
            stmt = stmt.limit(max_rows)
    return stmt.sql(dialect="clickhouse")
