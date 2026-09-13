import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-entity"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    tracker_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("TRACKER_REFRESH_INTERVAL_S", "30")))

    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_data"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))

    # Plain Postgres (Docker now, Azure later). When PG_HOST is set the Cloud SQL
    # Connector is bypassed and pg8000 connects directly.
    pg_host: str = field(default_factory=lambda: os.getenv("PG_HOST", ""))
    pg_port: int = field(default_factory=lambda: int(os.getenv("PG_PORT", "5432")))
    pg_sslmode: str = field(default_factory=lambda: os.getenv("PG_SSLMODE", "disable"))

    poison_redelivery_threshold: int = field(default_factory=lambda: int(os.getenv("POISON_REDELIVERY_THRESHOLD", "5")))
