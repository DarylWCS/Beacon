"""Read what exists on a ClickHouse server, as `LiveObject`s keyed like the registry.

Tables, views, materialized views and dictionaries come from one `system.tables` query,
and their DDL is `create_table_query`: the same text `SHOW CREATE` prints, on one line,
without a round trip per object (a Cloud estate has ~900). Server objects (users, roles,
settings profiles, quotas) are read with `SHOW CREATE` only for the names the registry
asks about; Cloud has users of its own that are none of our business. Grants are one
object per grantee, every GRANT and role grant as sorted lines. Row policies are one
object per policy per table, described by their filter and who they apply to.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.models.schema import object_id
from app.schema.registry import SCHEMA_DATABASES, SERVER

# Tables ClickHouse or Houseplant own, never registered and never "extra".
IGNORED_TABLES = {("ct_admin", "schema_migrations")}


@dataclass
class LiveObject:
    kind: str
    database: str
    name: str
    ddl: str

    @property
    def id(self) -> str:
        return object_id(self.kind, self.database, self.name)


def _in(values) -> str:
    return ", ".join(f"'{v}'" for v in values)


def kind_of_engine(engine: str) -> str:
    if engine == "View":
        return "view"
    if engine == "MaterializedView":
        return "materialized_view"
    if engine == "Dictionary":
        return "dictionary"
    return "table"


DATABASES_SQL = (f"SELECT name, engine, comment FROM system.databases "
                 f"WHERE name IN ({_in(SCHEMA_DATABASES)}) ORDER BY name")
# `.inner*` are the inner tables of views without TO; `.tmp*` the tables a refreshable view
# fills during a run and swaps in or drops at its end, so a check mid-refresh saw one extra.
TABLES_SQL = (f"SELECT database, name, engine, create_table_query FROM system.tables "
              f"WHERE database IN ({_in(SCHEMA_DATABASES)}) AND NOT startsWith(name, '.inner') "
              f"AND NOT startsWith(name, '.tmp') AND NOT is_temporary ORDER BY database, name")
POLICIES_SQL = (f"SELECT short_name, database, table, select_filter, is_restrictive, apply_to_all, "
                f"apply_to_list, apply_to_except FROM system.row_policies "
                f"WHERE database IN ({_in(SCHEMA_DATABASES)}) ORDER BY database, table, short_name")
GRANTS_SQL = ("SELECT ifNull(user_name, role_name) AS grantee, access_type, database, `table`, "
              "`column`, is_partial_revoke, grant_option FROM system.grants")
ROLE_GRANTS_SQL = ("SELECT ifNull(user_name, role_name) AS grantee, granted_role_name, "
                   "with_admin_option FROM system.role_grants")
SERVER_LISTS = {
    "user": "SELECT name FROM system.users",
    "role": "SELECT name FROM system.roles",
    "settings_profile": "SELECT name FROM system.settings_profiles",
    "quota": "SELECT name FROM system.quotas",
}
SHOW_KEYWORD = {"user": "USER", "role": "ROLE", "settings_profile": "SETTINGS PROFILE",
                "quota": "QUOTA"}


def policy_name(short_name: str, table: str) -> str:
    """Registry name of a row policy: `tenant_scope@scwt_task_raw` in its table's database."""
    return f"{short_name}@{table}"


def _quote(ident: str) -> str:
    return "`" + ident.replace("`", "``") + "`"


def read_tables(ch) -> list[LiveObject]:
    # The engine is left out: Cloud's databases are Replicated, a plain server's Atomic,
    # and neither is a design choice of ours.
    out = [LiveObject("database", name, name,
                      f"CREATE DATABASE {name}" + (f" COMMENT '{comment}'" if comment else ""))
           for name, _engine, comment in ch.query(DATABASES_SQL)]
    for database, name, engine, ddl in ch.query(TABLES_SQL):
        if (database, name) in IGNORED_TABLES:
            continue
        out.append(LiveObject(kind_of_engine(engine), database, name, ddl))
    return out


def read_policies(ch) -> list[LiveObject]:
    out = []
    for short, database, table, flt, restrictive, to_all, to_list, to_except in ch.query(POLICIES_SQL):
        ddl = (f"ROW POLICY {short} ON {database}.{table} AS "
               f"{'RESTRICTIVE' if restrictive else 'PERMISSIVE'} FOR SELECT USING {flt} TO "
               + ("ALL" if to_all else ", ".join(sorted(to_list or [])))
               + (f" EXCEPT {', '.join(sorted(to_except))}" if to_except else ""))
        out.append(LiveObject("row_policy", database, policy_name(short, table), ddl))
    return out


def read_grants(ch, grantees: set[str]) -> list[LiveObject]:
    lines: dict[str, list[str]] = {g: [] for g in grantees}
    for grantee, access, database, table, column, revoke, option in ch.query(GRANTS_SQL):
        if grantee in lines:
            on = ".".join(x for x in (database or "*", table or "*") if x)
            if column:
                on += f"({column})"
            verb = "REVOKE" if revoke else "GRANT"
            lines[grantee].append(f"{verb} {access} ON {on}{' WITH GRANT OPTION' if option else ''}")
    for grantee, role, admin in ch.query(ROLE_GRANTS_SQL):
        if grantee in lines:
            lines[grantee].append(f"GRANT ROLE {role}{' WITH ADMIN OPTION' if admin else ''}")
    # A grantee with no grants at all is absent, not an empty object.
    return [LiveObject("grant", SERVER, g, "\n".join(sorted(ls))) for g, ls in lines.items() if ls]


def read_server_objects(ch, wanted: dict[str, set[str]]) -> list[LiveObject]:
    """`wanted` maps a server kind (user, role, settings_profile, quota) to the names the
    registry has; only those are read."""
    out = []
    for kind, names in wanted.items():
        if not names or kind not in SERVER_LISTS:
            continue
        present = {r[0] for r in ch.query(SERVER_LISTS[kind])}
        for name in sorted(names & present):
            ddl = ch.query(f"SHOW CREATE {SHOW_KEYWORD[kind]} {_quote(name)}")[0][0]
            out.append(LiveObject(kind, SERVER, name, ddl))
    return out


def read_all(ch, wanted_server: dict[str, set[str]]) -> list[LiveObject]:
    """Everything on the server the schema manager knows how to compare."""
    grantees = wanted_server.get("grant", set())
    return (read_tables(ch) + read_policies(ch) + read_grants(ch, grantees)
            + read_server_objects(ch, {k: v for k, v in wanted_server.items() if k != "grant"}))


def read_some(ch, ids: list[str]) -> dict[str, LiveObject]:
    """Only the named objects (registry ids), for recording a build without reading the
    whole server."""
    tables, policies, server = set(), set(), {}
    for oid in ids:
        kind, _, rest = oid.partition(":")
        database, _, name = rest.partition(".")
        if kind == "row_policy":
            policies.add((database, name))
        elif kind in ("table", "view", "materialized_view", "dictionary"):
            tables.add((database, name))
        elif kind == "database":
            tables.add((database, None))
        else:
            server.setdefault(kind, set()).add(name)
    out: dict[str, LiveObject] = {}
    pairs = sorted((d, n) for d, n in tables if n)
    if pairs:
        rows = ch.query(
            "SELECT database, name, engine, create_table_query FROM system.tables "
            "WHERE (database, name) IN {p:Array(Tuple(String, String))}", {"p": pairs})
        for database, name, engine, ddl in rows:
            lo = LiveObject(kind_of_engine(engine), database, name, ddl)
            out[lo.id] = lo
    if any(n is None for _, n in tables):
        for lo in read_tables(ch):
            if lo.kind == "database" and (lo.database, None) in tables:
                out[lo.id] = lo
    if policies:
        for lo in read_policies(ch):
            if (lo.database, lo.name) in policies:
                out[lo.id] = lo
    if server:
        grantees = server.pop("grant", set())
        for lo in read_grants(ch, grantees) + read_server_objects(ch, server):
            out[lo.id] = lo
    return out
