import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # API
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    feed_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("FEED_REFRESH_INTERVAL_S", "30")))

    # DB2 source
    db2_dsn: str = field(default_factory=lambda: os.getenv("DB2_DSN", ""))

    # Cloud SQL — single instance, two databases
    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
    db_config_name: str = field(default_factory=lambda: os.getenv("DB_CONFIG_NAME", "ct_config"))
    db_data_name: str = field(default_factory=lambda: os.getenv("DB_DATA_NAME", "ct_data"))

    # Plain Postgres (Docker now, Azure later). When PG_HOST is set the Cloud SQL
    # Connector is bypassed and pg8000 connects directly.
    pg_host: str = field(default_factory=lambda: os.getenv("PG_HOST", ""))
    pg_port: int = field(default_factory=lambda: int(os.getenv("PG_PORT", "5432")))
    pg_sslmode: str = field(default_factory=lambda: os.getenv("PG_SSLMODE", "disable"))

    # Control-plane HTTP server
    api_host: str = field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: int(os.getenv("API_PORT", "8002")))

    # Snowflake (for snapshot feeds; reuses event-store key + account)
    snowflake_account: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ACCOUNT", ""))
    snowflake_user: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_USER", ""))
    snowflake_private_key_path: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", ""))
    snowflake_private_key_passphrase: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", ""))
    snowflake_warehouse: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_WAREHOUSE", "CT_INGEST_WH"))
    snowflake_role: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ROLE", "CT_INGEST_ROLE"))
    snowflake_snapshot_database: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_SNAPSHOT_DATABASE", "ct_snapshots"))

    # ClickHouse (for clickhouse batch sink)
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8443")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "default"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")

    # Tenant stamped on cdc seed rows. Must match the replica writers' TENANT_ID, or a
    # seeded row and the change that supersedes it land under different sorting keys and
    # the ReplacingMergeTree never collapses them.
    tenant_id: int = field(default_factory=lambda: int(os.getenv("TENANT_ID", "1")))
