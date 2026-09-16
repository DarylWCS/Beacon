"""ct-replica-writer -- consumes `ct.replica` and lands rows in ClickHouse, one table shape
per deployment (SINK_MODE=raw | current), batching per table.

Loop:
  1. drain this consumer's pending entries (XREADGROUP id "0") -- flush + ack -- until empty
  2. read new entries (">"), decode, buffer per feed
  3. flush every table the buffer says is ready; ack only what was inserted
  4. periodically refresh feeds from ct-api (ensure new tables) and XAUTOCLAIM entries
     abandoned by dead consumers
"""

import json
import logging
import signal
import time
from datetime import datetime, timezone

import redis

from buffer import TableBuffer
from config import Config
from connections import ConnectionClient
from loader import Feed, FeedLoader
from message import decode
from sinks import connect, make_sink

logger = logging.getLogger(__name__)

ACK_CHUNK = 1000


def ensure_group(r, stream: str, group: str) -> None:
    try:
        r.xgroup_create(stream, group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on '%s'", group, stream)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


class Writer:
    def __init__(self, cfg: Config, r, sink, loader: FeedLoader):
        self._cfg = cfg
        self._r = r
        self._sink = sink
        self._loader = loader
        self._feeds: dict[str, Feed] = {}
        self._ensured: set[str] = set()
        self._buffer = TableBuffer(cfg.table_batch_rows, cfg.flush_interval_s, cfg.max_buffered_rows)
        self._backoff_until: dict[str, float] = {}
        self._attempts: dict[str, int] = {}
        self._last_refresh = 0.0
        self._last_forced_refresh = 0.0
        self._last_autoclaim = 0.0
        self._rows_written = 0
        self.feeds_loaded = False   # True once the Config API has answered at least once
        self.running = True

    # -- feeds ---

    MIN_FORCED_REFRESH_S = 5.0

    def refresh_feeds(self, force: bool = False) -> bool:
        """Returns True if the feed set is known (this or an earlier fetch succeeded)."""
        now = time.monotonic()
        if not force and now - self._last_refresh < self._cfg.refresh_interval_s:
            return self.feeds_loaded
        self._last_refresh = now
        if not self._loader.refresh():
            return self.feeds_loaded
        self.feeds_loaded = True
        feeds = self._loader.snapshot()
        for fid, feed in feeds.items():
            prev = self._feeds.get(fid)
            if fid in self._ensured and prev == feed:
                continue
            if not self._sink.wants(feed):
                continue
            try:
                self._sink.ensure(feed)
                self._ensured.add(fid)
                logger.info("Ensured %s.%s for feed '%s'", feed.target_schema, self._sink.table(feed), feed.name)
            except Exception:
                logger.exception("ensure failed for feed '%s'; will retry", feed.name)
        for fid in list(self._feeds):
            if fid not in feeds:
                logger.info("Feed %s disabled or deleted; dropping its buffer (rows stay pending)", fid)
                self._buffer.clear(fid)
                self._ensured.discard(fid)
        self._feeds = feeds
        return True

    def _lookup_feed(self, feed_id: str) -> Feed | None:
        """Resolve a feed id, refreshing from the API first if it is unknown.

        A feed enabled moments ago can have rows on the stream before this writer's
        periodic refresh has seen it; dead-lettering those would lose real data. The
        forced refresh is rate-limited so a genuinely unknown id cannot hammer the API.
        """
        feed = self._feeds.get(feed_id)
        if feed is not None:
            return feed
        now = time.monotonic()
        if now - self._last_forced_refresh >= self.MIN_FORCED_REFRESH_S:
            self._last_forced_refresh = now
            logger.info("Unknown feed %s on stream; refreshing feeds from the Config API", feed_id)
            self.refresh_feeds(force=True)
            feed = self._feeds.get(feed_id)
        return feed

    # -- ingest ---

    def _dlq(self, msg_id: str, payload: dict, reason: str) -> None:
        fields = {"data": payload.get("data") or "", "reason": reason, "source_id": msg_id}
        self._r.xadd(self._cfg.dlq_stream, fields, maxlen=self._cfg.dlq_maxlen, approximate=True)
        self._r.xack(self._cfg.input_stream, self._cfg.consumer_group, msg_id)

    def ingest(self, entries) -> None:
        for msg_id, payload in entries:
            rr = decode(payload)
            if rr is None:
                logger.warning("DLQ %s: unparseable", msg_id)
                self._dlq(msg_id, payload, "unparseable")
                continue
            feed = self._lookup_feed(rr.feed_id)
            if feed is None:
                if not self.feeds_loaded:
                    # never DLQ on a guess: with no answer from the API yet, leave the
                    # entry pending and let the main loop retry once feeds are known
                    logger.warning("Feed set unknown (Config API unreachable); leaving %s pending", msg_id)
                    continue
                logger.warning("DLQ %s: feed %s is not an enabled cdc feed", msg_id, rr.feed_id)
                self._dlq(msg_id, payload, "unknown_feed")
                continue
            if not self._sink.wants(feed):
                # e.g. raw sink and keep_history=false: nothing to write for this table
                self._r.xack(self._cfg.input_stream, self._cfg.consumer_group, msg_id)
                continue
            if rr.feed_id not in self._ensured:
                try:
                    self._sink.ensure(feed)
                    self._ensured.add(rr.feed_id)
                except Exception:
                    logger.exception("ensure failed for feed '%s'; buffering anyway", feed.name)
            self._buffer.add(rr.feed_id, msg_id, rr)

    # -- flush ---

    def _ack(self, msg_ids: list[str]) -> None:
        for i in range(0, len(msg_ids), ACK_CHUNK):
            self._r.xack(self._cfg.input_stream, self._cfg.consumer_group, *msg_ids[i:i + ACK_CHUNK])

    def flush(self, feed_id: str) -> bool:
        now = time.monotonic()
        if now < self._backoff_until.get(feed_id, 0.0):
            return False
        feed = self._feeds.get(feed_id)
        items = self._buffer.take(feed_id)
        if feed is None or not items:
            self._buffer.clear(feed_id)
            return False
        try:
            n = self._sink.insert(feed, items)
        except Exception:
            attempts = self._attempts.get(feed_id, 0) + 1
            self._attempts[feed_id] = attempts
            delay = min(30.0, 2.0 ** attempts)
            self._backoff_until[feed_id] = now + delay
            logger.exception(
                "insert failed for %s.%s (%d rows); retry in %.0fs",
                feed.target_schema, self._sink.table(feed), len(items), delay,
            )
            self._write_status(feed, len(items), error="insert failed")
            return False
        self._ack([m for m, _ in items])
        self._buffer.clear(feed_id)
        self._attempts.pop(feed_id, None)
        self._backoff_until.pop(feed_id, None)
        self._rows_written += n
        logger.info("%s.%s: inserted %d rows from %d messages", feed.target_schema, self._sink.table(feed), n, len(items))
        self._write_status(feed, 0, error=None, flushed=n)
        return True

    def flush_ready(self) -> None:
        for fid in self._buffer.ready():
            self.flush(fid)

    def flush_all(self) -> None:
        for fid in self._buffer.feed_ids():
            self.flush(fid)

    def _write_status(self, feed: Feed, pending: int, error: str | None, flushed: int = 0) -> None:
        try:
            self._r.hset(
                self._cfg.status_key,
                f"{feed.target_schema}.{self._sink.table(feed)}",
                json.dumps({
                    "feed_id": feed.id,
                    "last_flush_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "rows_flushed": flushed,
                    "pending": pending or self._buffer.size(feed.id),
                    "total_rows_written": self._rows_written,
                    "error": error,
                }),
            )
        except Exception:
            logger.warning("status write failed", exc_info=True)

    # -- stream reads ---

    def drain_pending(self) -> None:
        """Re-deliver this consumer's own pending entries left by a previous run."""
        drained = 0
        while self.running:
            res = self._r.xreadgroup(
                self._cfg.consumer_group, self._cfg.consumer_name,
                {self._cfg.input_stream: "0"}, count=self._cfg.read_count,
            )
            entries = res[0][1] if res else []
            if not entries:
                break
            drained += len(entries)
            self.ingest(entries)
            self.flush_all()
            if self._buffer.total() > 0:
                # an insert is failing; stop draining so the main loop's backoff applies
                break
        if drained:
            logger.info("Drained %d pending entries from a previous run", drained)

    def autoclaim(self) -> None:
        now = time.monotonic()
        if now - self._last_autoclaim < self._cfg.autoclaim_idle_ms / 1000.0:
            return
        self._last_autoclaim = now
        try:
            res = self._r.xautoclaim(
                self._cfg.input_stream, self._cfg.consumer_group, self._cfg.consumer_name,
                min_idle_time=self._cfg.autoclaim_idle_ms, count=self._cfg.read_count,
            )
            entries = res[1] if isinstance(res, (list, tuple)) and len(res) > 1 else []
            if entries:
                logger.info("Claimed %d entries idle > %dms from other consumers", len(entries), self._cfg.autoclaim_idle_ms)
                self.ingest(entries)
        except Exception:
            logger.warning("XAUTOCLAIM failed", exc_info=True)

    def read_new(self) -> None:
        res = self._r.xreadgroup(
            self._cfg.consumer_group, self._cfg.consumer_name,
            {self._cfg.input_stream: ">"}, count=self._cfg.read_count, block=self._cfg.block_ms,
        )
        if res:
            self.ingest(res[0][1])

    # -- main ---

    def run(self) -> None:
        # Do not read the stream until the feed set is known; otherwise nothing
        # could be classified and rows would sit unacked or be dead-lettered.
        while self.running and not self.refresh_feeds(force=True):
            logger.warning("Config API unavailable; retrying feed load in 5s")
            time.sleep(5)
        if not self.running:
            return
        self.drain_pending()
        logger.info(
            "ct-replica-%s consuming %s (group=%s consumer=%s batch=%d rows / %.0fs / cap %d)",
            self._cfg.sink_mode, self._cfg.input_stream, self._cfg.consumer_group, self._cfg.consumer_name,
            self._cfg.table_batch_rows, self._cfg.flush_interval_s, self._cfg.max_buffered_rows,
        )
        while self.running:
            try:
                self.read_new()
                self.flush_ready()
                self.refresh_feeds()
                self.autoclaim()
            except redis.exceptions.ConnectionError:
                logger.exception("Redis connection error; retrying in 2s")
                time.sleep(2)
            except Exception:
                logger.exception("consumer loop error")
                time.sleep(1)
        logger.info("Stopping: flushing %d buffered rows", self._buffer.total())
        self.flush_all()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )
    cfg = Config()
    logger.info("ct-replica-writer starting -- mode=%s api=%s", cfg.sink_mode, cfg.ct_api_url)

    r = redis.from_url(cfg.redis_url, decode_responses=True)
    ensure_group(r, cfg.input_stream, cfg.consumer_group)
    client = connect(cfg)
    # Only built when a token is configured: without one, ct-api refuses the internal
    # resolve endpoint, and a feed naming a connection is skipped rather than written
    # to this writer's own environment, which may be a different server.
    connections = (
        ConnectionClient(cfg.ct_api_url, cfg.internal_token, cfg.refresh_interval_s)
        if cfg.internal_token else None
    )
    if connections is None:
        logger.warning(
            "CT_INTERNAL_TOKEN is not set: feeds that name a target connection will be "
            "skipped. Feeds without one use CLICKHOUSE_HOST=%s as before.", cfg.clickhouse_host,
        )
    writer = Writer(cfg, r, make_sink(cfg, client, connections), FeedLoader(cfg.ct_api_url))

    def handle_signal(sig, frame):
        logger.info("Received signal %s, stopping...", sig)
        writer.running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        writer.run()
    finally:
        try:
            client.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
