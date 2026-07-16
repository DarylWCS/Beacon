"""ct-writer orchestrator — one worker per configured event type, each writing
its typed stream `ct.events.<type>` into `ct_events.<type>_raw`.

Mirrors the refresh-from-config pattern of ct-accumulator/ct-entity, and the
buffer/ack consumer loop of ct-event-store.
"""

import json
import logging
import signal
import threading
import time

import redis

from buffer import EventBuffer
from clickhouse_writer import ClickHouseWriter
from config import Config
from event_conn import resolve_event_clickhouse
from loader import EventTypeLoader
from schema import slug

logger = logging.getLogger(__name__)


def ensure_group(r, stream: str, group: str) -> None:
    try:
        r.xgroup_create(stream, group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on '%s'", group, stream)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            return
        raise


class Orchestrator:
    """Reconciles configured event types into running per-type workers."""

    def __init__(self, config, writer, redis_client, loader, start_worker):
        self._config = config
        self._writer = writer
        self._redis = redis_client
        self._loader = loader
        self._start_worker = start_worker
        self._started: set[str] = set()

    def reconcile(self) -> list[str]:
        self._loader.refresh()
        snapshot = self._loader.snapshot()
        newly: list[str] = []
        for event_type, cfg in snapshot.items():
            if event_type in self._started:
                continue
            fields = cfg["fields"]
            stream = f"{self._config.routed_stream_prefix}{slug(event_type)}"
            try:
                self._writer.ensure_table(event_type, fields)
                if cfg.get("enable_current_table"):
                    self._writer.ensure_current(
                        event_type, fields,
                        cfg.get("current_entity_key", []),
                        cfg.get("current_version_field"),
                    )
                ensure_group(self._redis, stream, self._config.consumer_group)
                self._start_worker(event_type, fields)
                self._started.add(event_type)
                newly.append(event_type)
                logger.info("Started worker for event type '%s'", event_type)
            except Exception:
                logger.exception("Failed to start worker for '%s'; will retry", event_type)
        return newly


def run_worker(config: Config, event_type: str, fields: list[dict], writer: ClickHouseWriter,
               stop_event: threading.Event) -> None:
    """Per-type consumer loop. One Redis client + EventBuffer per worker.

    # On shutdown a partially-full buffer is left unflushed; those messages stay pending and are redelivered next start (RMT dedups on event_id).
    """
    r = redis.from_url(config.redis_url, decode_responses=True)
    stream = f"{config.routed_stream_prefix}{slug(event_type)}"
    consumer_name = f"writer-{event_type}"
    buffer = EventBuffer(batch_size=config.batch_size, flush_interval_s=config.flush_interval_s)

    try:
        while not stop_event.is_set():
            try:
                messages = r.xreadgroup(
                    config.consumer_group, consumer_name, {stream: ">"},
                    count=config.batch_count, block=config.block_ms,
                )
                for _s, entries in messages or []:
                    for msg_id, payload in entries:
                        raw = payload.get("data")
                        try:
                            event = json.loads(raw) if raw else None
                        except json.JSONDecodeError:
                            event = None
                        if not event or not event.get("event_id"):
                            logger.warning("[%s] dropping unparseable/event_id-less message %s", event_type, msg_id)
                            r.xack(stream, config.consumer_group, msg_id)
                            continue
                        buffer.add(msg_id, event)

                if buffer.should_flush():
                    items = buffer.take()
                    # items is empty when should_flush() fired on the time threshold with an empty buffer; skip insert+ack+clear in that case
                    if items:
                        try:
                            writer.insert_batch(event_type, fields, [e for _, e in items])
                            for mid, _ in items:
                                r.xack(stream, config.consumer_group, mid)
                            buffer.clear()
                        except Exception:
                            logger.exception("[%s] flush failed; will retry", event_type)
            except Exception:
                logger.exception("[%s] consumer loop error", event_type)
    finally:
        try:
            r.close()
        except Exception:
            pass


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )
    config = Config()
    resolve_event_clickhouse(config)
    logger.info("ct-writer starting -- api=%s prefix=%s", config.ct_api_url, config.routed_stream_prefix)

    writer = ClickHouseWriter(config)
    writer.ensure_database()
    loader = EventTypeLoader(config.ct_api_url, config.refresh_interval_s)

    stop_event = threading.Event()
    threads: list[threading.Thread] = []

    def start_worker(event_type: str, fields: list[dict]) -> None:
        t = threading.Thread(
            target=run_worker, args=(config, event_type, fields, writer, stop_event),
            name=f"worker-{event_type}", daemon=True,
        )
        t.start()
        threads.append(t)

    orch = Orchestrator(config, writer, redis.from_url(config.redis_url, decode_responses=True),
                        loader, start_worker)

    running = True

    def handle_signal(sig, frame):
        nonlocal running
        logger.info("Received signal %s, stopping...", sig)
        running = False
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    while running:
        orch.reconcile()
        # sleep in short slices so shutdown is responsive
        for _ in range(config.refresh_interval_s):
            if not running:
                break
            time.sleep(1)

    logger.info("Shutting down ct-writer")
    writer.close()


if __name__ == "__main__":
    main()
