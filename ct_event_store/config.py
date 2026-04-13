import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "event-store"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_events"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
