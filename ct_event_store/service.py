"""Event Store Service — consumes the Redis events stream and persists every
event to the configured sink (Postgres, Snowflake, or ClickHouse)."""

import json
import logging
import signal
import sys

import redis

from buffer import EventBuffer
from config import Config

logger = logging.getLogger(__name__)


def _build_sink(config: Config):
    """Pick a sink implementation based on config.event_sink."""
    sink_name = config.event_sink.lower().strip()
    if sink_name == "postgres":
        from sinks.postgres import PostgresSink
        return PostgresSink(config)
    if sink_name == "snowflake":
        from sinks.snowflake import SnowflakeSink
        return SnowflakeSink(config)
    if sink_name == "clickhouse":
        from sinks.clickhouse import ClickHouseSink
        return ClickHouseSink(config)
    raise ValueError(
        f"Unknown EVENT_SINK: {config.event_sink!r} "
        "(expected 'postgres', 'snowflake', or 'clickhouse')"
    )


def _flush(buffer: EventBuffer, sink, r: redis.Redis, stream: str, group: str) -> int:
    """Flush the buffer through the sink. On success, ACK every msg_id and clear
    the buffer. On failure, leave the buffer intact (Redis will redeliver)."""
    items = buffer.take()
    if not items:
        return 0
    events = [e for _, e in items]
    sink.write_batch(events)            # may raise — caller decides what to do
    for msg_id, _ in items:
        r.xack(stream, group, msg_id)
    buffer.clear()
    return len(items)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()

    if config.event_sink.lower().strip() == "clickhouse":
        from event_conn import resolve_event_clickhouse
        resolve_event_clickhouse(config)

    logger.info(
        "Event Store starting -- sink=%s batch_size=%d flush_interval_s=%.1f",
        config.event_sink, config.batch_size, config.flush_interval_s,
    )

    sink = _build_sink(config)
    sink.ensure_ready()

    buffer = EventBuffer(
        batch_size=config.batch_size,
        flush_interval_s=config.flush_interval_s,
    )

    r = redis.from_url(config.redis_url, decode_responses=True)

    try:
        r.xgroup_create(config.input_stream, config.consumer_group, id="0", mkstream=True)
        logger.info("Created consumer group '%s' on stream '%s'", config.consumer_group, config.input_stream)
    except redis.exceptions.ResponseError as e:
        if "BUSYGROUP" in str(e):
            logger.info("Consumer group '%s' already exists", config.consumer_group)
        else:
            raise

    running = True

    def handle_signal(sig, frame):
        nonlocal running
        logger.info("Received signal %s, stopping...", sig)
        running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info("Event Store consuming from '%s' (group=%s)", config.input_stream, config.consumer_group)

    total_stored = 0
    total_errors = 0

    while running:
        try:
            messages = r.xreadgroup(
                config.consumer_group,
                config.consumer_name,
                {config.input_stream: ">"},
                count=100,
                block=1000,
            )

            for stream_name, entries in messages or []:
                for msg_id, payload in entries:
                    try:
                        event = json.loads(payload.get("data", "{}"))
                    except json.JSONDecodeError:
                        logger.warning("Invalid JSON in message %s; XACK to drop", msg_id)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue
                    if not event.get("event_id"):
                        logger.warning("Skipping message %s -- no event_id", msg_id)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue
                    buffer.add(msg_id, event)

            if buffer.should_flush():
                try:
                    n = _flush(buffer, sink, r, config.input_stream, config.consumer_group)
                    total_stored += n
                    if total_stored and total_stored // 100 != (total_stored - n) // 100:
                        logger.info("Stored %d events", total_stored)
                except Exception:
                    logger.exception("Flush failed; will retry on next iteration")
                    total_errors += 1

        except Exception:
            logger.exception("Consumer loop error")

    # Graceful shutdown: final flush
    try:
        n = _flush(buffer, sink, r, config.input_stream, config.consumer_group)
        total_stored += n
    except Exception:
        logger.exception("Final flush failed")
        total_errors += 1

    logger.info("Shutting down -- stored=%d errors=%d", total_stored, total_errors)
    try:
        sink.close()
    except Exception:
        pass
    if config.event_sink.lower().strip() == "postgres":
        from sinks.postgres import PostgresSink
        PostgresSink.close_global_connector()


if __name__ == "__main__":
    main()
