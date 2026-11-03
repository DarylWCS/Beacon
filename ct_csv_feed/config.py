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
    # 1,000,000, not 5,000,000: consumed entries stay until MAXLEN trims them, at about 1.7 KB each, and 5M of them (8.4 GB) got Redis OOM-killed on 2026-10-07.
    # Must match cdc-service, which publishes to the same stream.
    replica_stream_maxlen: int = field(default_factory=lambda: int(os.getenv("REPLICA_STREAM_MAXLEN", "1000000")))
    status_key: str = field(default_factory=lambda: os.getenv("STATUS_KEY", "ct.csv.status"))
    # How often to drop ct.csv.status entries of deleted (or renamed) feeds. A disabled
    # feed keeps its entry.
    status_prune_interval_s: float = field(default_factory=lambda: float(os.getenv("STATUS_PRUNE_INTERVAL_S", "600")))

    # Publish pacing. high_water is deliberately well under maxlen: the point is to stop
    # long before the stream would trim anything unconsumed.
    publish_chunk_rows: int = field(default_factory=lambda: int(os.getenv("PUBLISH_CHUNK_ROWS", "5000")))
    stream_high_water: int = field(default_factory=lambda: int(os.getenv("CSV_STREAM_HIGH_WATER", "500000")))
    backpressure_poll_s: float = field(default_factory=lambda: float(os.getenv("BACKPRESSURE_POLL_S", "5")))
    sort_chunk_rows: int = field(default_factory=lambda: int(os.getenv("SORT_CHUNK_ROWS", "200000")))

    # Config API (csv-sourced cdc feeds, and the run records the UI shows)
    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    internal_token: str = field(default_factory=lambda: os.getenv("CT_INTERNAL_TOKEN", ""))
    refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("REFRESH_INTERVAL_S", "30")))

    # How often to look for new drops. A daily feed does not need a tight loop; this is
    # mostly about picking a file up soon after it lands rather than on a fixed clock.
    scan_interval_s: float = field(default_factory=lambda: float(os.getenv("SCAN_INTERVAL_S", "60")))

    # Parallelism and scratch space (docs/superpowers/specs/2026-10-06-csv-feed-parallel-design.md).
    # `workers` feeds run at once, each in its own process. `work_dir` holds sort chunks,
    # staging and merged files: container-local disk, never the Windows bind mount, and
    # emptied at startup -- so it must never be, contain, or sit inside state_dir or
    # csv_root, or that cleanup would delete baselines or drops.
    workers: int = field(default_factory=lambda: int(os.getenv("CSV_WORKERS", "3")))
    work_dir: str = field(default_factory=lambda: os.getenv("CSV_WORK_DIR", "/work"))

    def __post_init__(self):
        if self.workers < 1:
            raise ValueError(f"CSV_WORKERS must be at least 1, not {self.workers}")
        for name, other in (("CSV_STATE_DIR", self.state_dir), ("CSV_ROOT", self.csv_root)):
            if _overlaps(self.work_dir, other):
                raise ValueError(
                    f"CSV_WORK_DIR ({self.work_dir}) overlaps {name} ({other}). The work dir is "
                    f"emptied at startup, so it must be a separate directory, e.g. /work."
                )
        if self.stream_high_water >= self.replica_stream_maxlen:
            raise ValueError(
                f"CSV_STREAM_HIGH_WATER ({self.stream_high_water}) must be below "
                f"REPLICA_STREAM_MAXLEN ({self.replica_stream_maxlen}), or backpressure "
                f"never engages and the stream trims unconsumed entries"
            )


def _overlaps(a: str, b: str) -> bool:
    """True when one path is the other, or either contains the other."""
    ra, rb = os.path.realpath(os.path.abspath(a)), os.path.realpath(os.path.abspath(b))
    try:
        common = os.path.commonpath([ra, rb])
    except ValueError:          # different drives on Windows
        return False
    return common in (ra, rb)


# Business date from the file name, e.g. SCWT_TASK_2026-09-29.csv or SCWT_TASK_20260929.csv.gz
BUSINESS_DATE_RE = re.compile(r"(\d{4})-?(\d{2})-?(\d{2})")
