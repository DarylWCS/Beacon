import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # API
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8000/api/v1"))
    mapping_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("MAPPING_REFRESH_INTERVAL_S", "60")))

    # DB2
    db2_dsn: str = field(default_factory=lambda: os.getenv("DB2_DSN", ""))
    source_connection: str = field(default_factory=lambda: os.getenv("CDC_SOURCE_CONNECTION", ""))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    source_tables: list[str] = field(default_factory=lambda: [
        t.strip() for t in os.getenv(
            "CDC_SOURCE_TABLES",
            "CSNX.SCWT_ITEM_MOVEMENT,CSNX.SCWT_TASK,CSNX.SCWT_ADJUSTMENT,CSNX.SCWT_ASSIGN_DETAIL,CSNX.SCWT_ASSIGN_HEADER",
        ).split(",")
    ])
    control_schema: str = field(default_factory=lambda: os.getenv("CDC_CONTROL_SCHEMA", "ASN"))
    poll_interval_s: float = field(default_factory=lambda: float(os.getenv("CDC_POLL_INTERVAL_S", "1.0")))

    # Redis
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    output_stream: str = field(default_factory=lambda: os.getenv("OUTPUT_STREAM", "ct.events"))
