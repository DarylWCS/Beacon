import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8000/api/v1"))
    kafka_bootstrap_servers: str = field(default_factory=lambda: os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"))
    kafka_cdc_topics: str = field(default_factory=lambda: os.getenv("KAFKA_CDC_TOPICS", "cdc.csnx.*"))
    kafka_output_topic: str = field(default_factory=lambda: os.getenv("KAFKA_OUTPUT_TOPIC", "ct.events"))
    kafka_group_id: str = field(default_factory=lambda: os.getenv("KAFKA_GROUP_ID", "ct-csnx-transformer"))
    mapping_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("MAPPING_REFRESH_INTERVAL_S", "60")))
    # DB2 connection for lookups (optional -- lookups are skipped if not configured)
    db2_dsn: str = field(default_factory=lambda: os.getenv("DB2_DSN", ""))
