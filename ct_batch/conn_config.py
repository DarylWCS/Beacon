"""Adapter mapping a resolved connection (from ct-api /resolved) onto the
attribute names the existing sinks/source read off the global Config."""


class ConnConfig:
    def __init__(self, resolved: dict) -> None:
        self.conn_type = resolved["conn_type"]
        p = resolved.get("params", {}) or {}
        s = resolved.get("secrets", {}) or {}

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
            self.clickhouse_port = int(p.get("port", 8123))
            self.clickhouse_user = p.get("user", "")
            self.clickhouse_password = s.get("password", "")
            self.clickhouse_database = p.get("database", "default")
            self.clickhouse_secure = bool(p.get("secure", True))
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
