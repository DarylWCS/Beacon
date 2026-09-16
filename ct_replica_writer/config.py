import os
import socket
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Which table this deployment writes: "raw" (<t>_raw MergeTree) or "current" (<t>_current RMT)
    sink_mode: str = field(default_factory=lambda: os.getenv("SINK_MODE", "").strip().lower())

    # Redis
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.replica"))
    dlq_stream: str = field(default_factory=lambda: os.getenv("DLQ_STREAM", "ct.replica._dlq"))
    dlq_maxlen: int = field(default_factory=lambda: int(os.getenv("DLQ_MAXLEN", "100000")))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", ""))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", socket.gethostname()))
    block_ms: int = field(default_factory=lambda: int(os.getenv("BLOCK_MS", "500")))
    read_count: int = field(default_factory=lambda: int(os.getenv("READ_COUNT", "2000")))
    autoclaim_idle_ms: int = field(default_factory=lambda: int(os.getenv("AUTOCLAIM_IDLE_MS", "300000")))

    # Per-table batching
    table_batch_rows: int = field(default_factory=lambda: int(os.getenv("TABLE_BATCH_ROWS", "20000")))
    flush_interval_s: float = field(default_factory=lambda: float(os.getenv("FLUSH_INTERVAL_S", "5")))
    max_buffered_rows: int = field(default_factory=lambda: int(os.getenv("MAX_BUFFERED_ROWS", "200000")))

    # Tenant stamped on every replica row. The POC is single-tenant; the column exists
    # (and leads every sorting key) so a second tenant does not mean rebuilding the
    # tables. Keep it in step with ct_batch's TENANT_ID, which stamps the seed rows.
    tenant_id: int = field(default_factory=lambda: int(os.getenv("TENANT_ID", "1")))

    # Config API (cdc feeds)
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    # Required to resolve a feed's target connection. Without it a feed that names one
    # is skipped rather than written to the environment default.
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("REFRESH_INTERVAL_S", "30")))
    status_key: str = field(default_factory=lambda: os.getenv("STATUS_KEY", ""))

    # ClickHouse
    clickhouse_host: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_HOST", ""))
    clickhouse_port: int = field(default_factory=lambda: int(os.getenv("CLICKHOUSE_PORT", "8123")))
    clickhouse_user: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_USER", ""))
    clickhouse_password: str = field(default_factory=lambda: os.getenv("CLICKHOUSE_PASSWORD", ""))
    clickhouse_secure: bool = field(default_factory=lambda: os.getenv("CLICKHOUSE_SECURE", "true").lower() == "true")

    def __post_init__(self):
        if self.sink_mode not in ("raw", "current"):
            raise ValueError(f"SINK_MODE must be 'raw' or 'current', got {self.sink_mode!r}")
        if not self.consumer_group:
            self.consumer_group = f"replica-{self.sink_mode}"
        if not self.status_key:
            self.status_key = f"ct.replica.status.{self.sink_mode}"
