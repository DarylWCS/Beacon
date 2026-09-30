"""Adapter mapping a resolved connection (from ct-api /resolved) onto the
attribute names the existing sinks/source read off the global Config."""

import os


def _as_int(value, default: int) -> int:
    """Coerce a param to int, tolerating empty strings / None (a cleared UI
    field arrives as '' and must not raise; fall back to the default)."""
    if value is None or value == "":
        return default
    return int(value)


def _as_bool(value, default: bool) -> bool:
    """Coerce a param to bool. JSON booleans pass through; strings like
    'false'/'0' are honored (plain bool('false') would be True)."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


class ConnConfig:
    def __init__(self, resolved: dict) -> None:
        self.conn_type = resolved["conn_type"]
        p = resolved.get("params", {}) or {}
        s = resolved.get("secrets", {}) or {}

        # Deployment-level, not a property of the connection: the sinks stamp every
        # row with it, so it has to be here too or a feed that targets a *connection*
        # (rather than the env defaults) fails with AttributeError. Same env var and
        # default as Config.tenant_id, and it must agree with the replica writers'
        # TENANT_ID.
        self.tenant_id = _as_int(os.getenv("TENANT_ID"), 1)

        if self.conn_type == "db2":
            self.db2_dsn = (
                f"DATABASE={p.get('database','')};HOSTNAME={p.get('host','')};"
                f"PORT={p.get('port','')};PROTOCOL=TCPIP;"
                f"UID={p.get('user','')};PWD={s.get('password','')}"
            )
        elif self.conn_type == "postgres":
            self.cloud_sql_instance = p.get("instance", "")
            self.db_user = p.get("user", "")
            self.db_password = s.get("password", "")
            self.db_data_name = p.get("db", "")
            self.db_config_name = p.get("db", "")
        elif self.conn_type == "clickhouse":
            self.clickhouse_host = p.get("host", "")
            self.clickhouse_port = _as_int(p.get("port"), 8123)
            self.clickhouse_user = p.get("user", "")
            self.clickhouse_password = s.get("password", "")
            self.clickhouse_database = p.get("database", "default")
            # Default to non-TLS (matches an unchecked "Secure" box); only a
            # truthy 'secure' param turns on TLS.
            self.clickhouse_secure = _as_bool(p.get("secure"), False)
        elif self.conn_type == "csv":
            self.csv_root = p.get("root", "")
        elif self.conn_type == "snowflake":
            self.snowflake_account = p.get("account", "")
            self.snowflake_user = p.get("user", "")
            self.snowflake_warehouse = p.get("warehouse", "CT_INGEST_WH")
            self.snowflake_role = p.get("role", "CT_INGEST_ROLE")
            self.snowflake_snapshot_database = p.get("database", "ct_snapshots")
            self.snowflake_private_key_path = p.get("private_key_path", "")
            self.snowflake_private_key_passphrase = s.get("passphrase", "")
        else:
            raise ValueError(f"Unknown conn_type {self.conn_type!r}")
