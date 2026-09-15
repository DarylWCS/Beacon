"""Loads batch feed configurations from the CT Config API."""

import logging
import threading
import time
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass
class BatchFeedColumn:
    source_column: str
    target_column: str
    target_type: str
    transform: str | None = None
    nullable: bool = True
    is_primary_key: bool = False
    ordinal: int = 0
    source_type: str | None = None


@dataclass
class BatchFeed:
    id: str
    name: str
    source_type: str
    source_config: dict
    target_schema: str
    target_table: str
    load_mode: str  # 'full_refresh' | 'incremental' | 'snapshot_append' | 'cdc'
    schedule_cron: str | None  # None for cdc feeds (driven by the CDC poller, not cron)
    enabled: bool
    batch_size: int
    auto_create_target: bool
    target_type: str = "postgres"  # 'postgres' | 'snowflake' | 'clickhouse'
    target_config: dict = field(default_factory=dict)
    keep_history: bool = True          # cdc only: whether <table>_raw exists
    retention_months: int | None = None  # cdc only: TTL on <table>_raw
    primary_key_columns: list[str] = field(default_factory=list)
    watermark_column: str | None = None
    watermark_value: str | None = None
    snapshot_date_column: str | None = None
    columns: list[BatchFeedColumn] = field(default_factory=list)
    description: str | None = None
    updated_at: str | None = None
    source_connection_id: str | None = None
    target_connection_id: str | None = None


def _parse_feed(item: dict) -> BatchFeed:
    cols = [
        BatchFeedColumn(
            source_column=c["source_column"],
            target_column=c["target_column"],
            target_type=c["target_type"],
            transform=c.get("transform"),
            nullable=c.get("nullable", True),
            is_primary_key=c.get("is_primary_key", False),
            ordinal=c.get("ordinal", 0),
            source_type=c.get("source_type"),
        )
        for c in item.get("columns", [])
    ]
    cols.sort(key=lambda c: c.ordinal)
    return BatchFeed(
        id=item["id"],
        name=item["name"],
        source_type=item["source_type"],
        source_config=item.get("source_config") or {},
        target_type=item.get("target_type") or "postgres",
        target_config=item.get("target_config") or {},
        target_schema=item["target_schema"],
        target_table=item["target_table"],
        load_mode=item["load_mode"],
        schedule_cron=item.get("schedule_cron"),
        enabled=item.get("enabled", True),
        batch_size=item.get("batch_size", 5000),
        auto_create_target=item.get("auto_create_target", True),
        keep_history=item.get("keep_history", True),
        retention_months=item.get("retention_months"),
        primary_key_columns=item.get("primary_key_columns") or [],
        watermark_column=item.get("watermark_column"),
        watermark_value=item.get("watermark_value"),
        snapshot_date_column=item.get("snapshot_date_column"),
        columns=cols,
        description=item.get("description"),
        updated_at=item.get("updated_at"),
        source_connection_id=item.get("source_connection_id"),
        target_connection_id=item.get("target_connection_id"),
    )


class FeedLoader:
    """Fetches batch feeds from ct-api and exposes them to the scheduler."""

    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._feeds_by_id: dict[str, BatchFeed] = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> list[BatchFeed]:
        url = f"{self._api_url}/batch-feeds?enabled=true"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            feeds = [_parse_feed(item) for item in resp.json()]
            with self._lock:
                self._feeds_by_id = {f.id: f for f in feeds}
                self._last_refresh = time.monotonic()
            logger.info("Loaded %d enabled batch feeds", len(feeds))
            return feeds
        except Exception:
            logger.exception("Failed to refresh batch feeds from %s", url)
            with self._lock:
                return list(self._feeds_by_id.values())

    def refresh_if_stale(self) -> list[BatchFeed]:
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            return self.refresh()
        with self._lock:
            return list(self._feeds_by_id.values())

    def get(self, feed_id: str) -> BatchFeed | None:
        with self._lock:
            return self._feeds_by_id.get(feed_id)

    def all(self) -> list[BatchFeed]:
        with self._lock:
            return list(self._feeds_by_id.values())
