"""Loads cdc batch feeds (the replica table definitions) from the CT Config API."""

import logging
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Column:
    source_column: str
    target_column: str
    target_type: str
    transform: str | None = None
    nullable: bool = True


@dataclass(frozen=True)
class Feed:
    id: str
    name: str
    target_schema: str          # ClickHouse database
    target_table: str           # base name; writers append _raw / _current
    primary_key_columns: tuple[str, ...]
    keep_history: bool
    retention_months: int | None
    # Set in the Config UI on the feed's edit page. None means "use the writer's own
    # CLICKHOUSE_* environment", which is how every feed behaved before this existed.
    target_connection_id: str | None = None
    columns: tuple[Column, ...] = field(default_factory=tuple)


def parse_feeds(items: list[dict]) -> dict[str, Feed]:
    out: dict[str, Feed] = {}
    for item in items:
        cols = sorted(item.get("columns", []), key=lambda c: c.get("ordinal", 0))
        feed = Feed(
            id=item["id"],
            name=item["name"],
            target_schema=item["target_schema"],
            target_table=item["target_table"],
            primary_key_columns=tuple(item.get("primary_key_columns") or []),
            keep_history=bool(item.get("keep_history", True)),
            retention_months=item.get("retention_months"),
            target_connection_id=item.get("target_connection_id") or None,
            columns=tuple(
                Column(
                    source_column=c["source_column"],
                    target_column=c["target_column"],
                    target_type=c["target_type"],
                    transform=c.get("transform"),
                    nullable=bool(c.get("nullable", True)),
                )
                for c in cols
            ),
        )
        if not feed.columns:
            logger.warning("cdc feed %s (%s) has no columns; skipping", feed.name, feed.id)
            continue
        if not feed.primary_key_columns:
            logger.warning("cdc feed %s (%s) has no primary key columns; skipping", feed.name, feed.id)
            continue
        out[feed.id] = feed
    return out


class FeedLoader:
    def __init__(self, api_url: str):
        self._api_url = api_url.rstrip("/")
        self._feeds: dict[str, Feed] = {}
        self._lock = threading.Lock()

    def fetch(self) -> dict[str, Feed]:
        resp = requests.get(f"{self._api_url}/batch-feeds?enabled=true&load_mode=cdc", timeout=10)
        resp.raise_for_status()
        return parse_feeds(resp.json())

    def refresh(self) -> bool:
        """Returns True if the fetch succeeded (even if nothing changed)."""
        try:
            feeds = self.fetch()
        except Exception:
            logger.exception("Failed to refresh cdc feeds from %s", self._api_url)
            return False
        with self._lock:
            self._feeds = feeds
        logger.info("Loaded %d enabled cdc feeds", len(feeds))
        return True

    def snapshot(self) -> dict[str, Feed]:
        with self._lock:
            return dict(self._feeds)
