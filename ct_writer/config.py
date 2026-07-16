import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Redis
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    routed_stream_prefix: str = field(default_factory=lambda: os.getenv("ROUTED_STREAM_PREFIX", "ct.events."))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-writer"))
    block_ms: int = field(default_factory=lambda: int(os.getenv("BLOCK_MS", "1000")))
    batch_count: int = field(default_factory=lambda: int(os.getenv("BATCH_COUNT", "100")))

    # Config API
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("REFRESH_INTERVAL_S", "30")))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))

    # Batching
    batch_size: int = field(default_factory=lambda: int(os.getenv("BATCH_SIZE", "500")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "10")))

    # ClickHouse
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8123")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_database: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_DATABASE", "ct_events"))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")
