import os
import re
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Where the customer drops snapshots, and where baselines are kept. `state_dir`
    # must be on a volume that survives a container restart: losing a baseline means the
    # next run cannot tell a change from a delete, and it refuses to guess.
    csv_root: str = field(default_factory=lambda: os.getenv("CSV_ROOT", "/data/csv"))
    state_dir: str = field(default_factory=lambda: os.getenv("CSV_STATE_DIR", "/data/csv/.state"))
    retain_days: int = field(default_factory=lambda: int(os.getenv("CSV_RETAIN_DAYS", "7")))

    # Redis / ct.replica. Must match the replica writers' INPUT_STREAM and the poller's
    # REPLICA_STREAM -- all three are the same stream.
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    replica_stream: str = field(default_factory=lambda: os.getenv("REPLICA_STREAM", "ct.replica"))
    replica_stream_maxlen: int = field(default_factory=lambda: int(os.getenv("REPLICA_STREAM_MAXLEN", "5000000")))
    status_key: str = field(default_factory=lambda: os.getenv("STATUS_KEY", "ct.csv.status"))

    # Publish pacing. high_water is deliberately well under maxlen: the point is to stop
    # long before the stream would trim anything unconsumed.
    publish_chunk_rows: int = field(default_factory=lambda: int(os.getenv("PUBLISH_CHUNK_ROWS", "5000")))
    stream_high_water: int = field(default_factory=lambda: int(os.getenv("CSV_STREAM_HIGH_WATER", "2000000")))
    backpressure_poll_s: float = field(default_factory=lambda: float(os.getenv("BACKPRESSURE_POLL_S", "5")))
    sort_chunk_rows: int = field(default_factory=lambda: int(os.getenv("SORT_CHUNK_ROWS", "200000")))

    # Config API (csv-sourced cdc feeds, and the run records the UI shows)
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("REFRESH_INTERVAL_S", "30")))

    # How often to look for new drops. A daily feed does not need a tight loop; this is
    # mostly about picking a file up soon after it lands rather than on a fixed clock.
    scan_interval_s: float = field(default_factory=lambda: float(os.getenv("SCAN_INTERVAL_S", "60")))

    def __post_init__(self):
        if self.stream_high_water >= self.replica_stream_maxlen:
            raise ValueError(
                f"CSV_STREAM_HIGH_WATER ({self.stream_high_water}) must be below "
                f"REPLICA_STREAM_MAXLEN ({self.replica_stream_maxlen}), or backpressure "
                f"never engages and the stream trims unconsumed entries"
            )


# Business date from the file name, e.g. SCWT_TASK_2026-09-29.csv or SCWT_TASK_20260929.csv.gz
BUSINESS_DATE_RE = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})")
