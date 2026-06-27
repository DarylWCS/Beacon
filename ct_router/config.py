import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "ct-router"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "router-1"))
    routed_stream_prefix: str = field(default_factory=lambda: os.getenv("ROUTED_STREAM_PREFIX", "ct.events."))
    dlq_stream: str = field(default_factory=lambda: os.getenv("DLQ_STREAM", "ct.events._dlq"))
    stream_maxlen: int = field(default_factory=lambda: int(os.getenv("STREAM_MAXLEN", "1000000")))
    batch_count: int = field(default_factory=lambda: int(os.getenv("BATCH_COUNT", "100")))
    block_ms: int = field(default_factory=lambda: int(os.getenv("BLOCK_MS", "1000")))
