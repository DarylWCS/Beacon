import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # --- Redis (unchanged) ---
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "event-store"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    # --- ct-api (for resolving the UI-designated ClickHouse connection) ---
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", ""))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))

    # --- Sink selection + batching ---
    event_sink: str = field(default_factory=lambda: os.getenv("EVENT_SINK", "postgres"))
    batch_size: int = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "500")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "10")))

    # --- Postgres (used when event_sink == "postgres") ---
    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_events"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
    # Plain Postgres when PG_HOST is set (bypasses the Cloud SQL Connector)
    pg_host: str = field(default_factory=lambda: os.getenv("PG_HOST", ""))
    pg_port: int = field(default_factory=lambda: int(os.getenv("PG_PORT", "5432")))
    pg_sslmode: str = field(default_factory=lambda: os.getenv("PG_SSLMODE", "disable"))

    # --- Snowflake (used when event_sink == "snowflake") ---
    snowflake_account: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ACCOUNT", ""))
    snowflake_user: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_USER", ""))
    snowflake_password: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PASSWORD", ""))
    snowflake_private_key_path: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", ""))
    snowflake_private_key_passphrase: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", ""))
    snowflake_warehouse: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_WAREHOUSE", "CT_INGEST_WH"))
    snowflake_database: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_DATABASE", "ct_events"))
    snowflake_schema: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_SCHEMA", "public"))
    snowflake_role: str = field(default_factory=lambda: os.getenv("SNOWFLAKE_ROLE", "CT_INGEST_ROLE"))

    # --- ClickHouse (used when event_sink == "clickhouse") ---
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8443")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")
