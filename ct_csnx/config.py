import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8000/api/v1"))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    stream_prefix: str = field(default_factory=lambda: os.getenv("STREAM_PREFIX", "cdc.csnx"))
    output_stream: str = field(default_factory=lambda: os.getenv("OUTPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-csnx-transformer"))
    mapping_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("MAPPING_REFRESH_INTERVAL_S", "60")))
    # DB2 connection for lookups (optional -- lookups are skipped if not configured)
    db2_dsn: str = field(default_factory=lambda: os.getenv("DB2_DSN", ""))
