"""Router service — consumes the firehose `ct.events` and re-publishes each event
to its per-type stream `ct.events.<event_type>` (or the DLQ for poison messages)."""

import json
import logging
import signal
import time

import redis

from config import Config
from router import decide_route

logger = logging.getLogger(__name__)


def handle_entry(r, config: Config, payload: dict) -> bool:
    """Route one stream entry. Returns True if it was published (caller should
    XACK), False if the publish failed (leave unacked for redelivery)."""
    raw = payload.get("data")
    try:
        event = json.loads(raw) if raw else None
    except json.JSONDecodeError:
        event = None

    decision = decide_route(event, config.routed_stream_prefix, config.dlq_stream)
    fields = {"data": raw if raw is not None else ""}
    if decision.reason is not None:
        fields["reason"] = decision.reason
    try:
        r.xadd(decision.stream, fields, maxlen=config.stream_maxlen, approximate=True)
        return True
    except Exception:
        logger.exception("Failed to publish to %s; will retry", decision.stream)
        return False


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )
    config = Config()
    logger.info("Router starting -- input=%s prefix=%s", config.input_stream, config.routed_stream_prefix)

    r = redis.from_url(config.redis_url, decode_responses=True)

    try:
        r.xgroup_create(config.input_stream, config.consumer_group, id="0", mkstream=True)
        logger.info("Created consumer group '%s'", config.consumer_group)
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

    total_routed = 0
    while running:
        try:
            messages = r.xreadgroup(
                config.consumer_group,
                config.consumer_name,
                {config.input_stream: ">"},
                count=config.batch_count,
                block=config.block_ms,
            )
            for _stream, entries in messages or []:
                for msg_id, payload in entries:
                    if handle_entry(r, config, payload):
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        total_routed += 1
                        if total_routed % 100 == 0:
                            logger.info("Routed %d events", total_routed)
        except Exception:
            logger.exception("Consumer loop error")
            time.sleep(1)

    logger.info("Shutting down -- routed=%d", total_routed)


if __name__ == "__main__":
    main()
