"""Event Store Service -- consumes all events from Redis and stores them in PostgreSQL."""

import json
import logging
import signal
import sys

import redis

from config import Config
from db import get_connection, close_connector
from store import ensure_table, insert_event

logger = logging.getLogger(__name__)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()

    # Connect to PostgreSQL
    conn = get_connection(config)
    ensure_table(conn)

    # Connect to Redis
    r = redis.from_url(config.redis_url, decode_responses=True)

    # Create consumer group (ignore if it already exists)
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

    logger.info("Event Store Service started -- consuming from '%s'", config.input_stream)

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

            if not messages:
                continue

            for stream_name, entries in messages:
                for msg_id, msg_data in entries:
                    try:
                        event = json.loads(msg_data.get("data", "{}"))
                        if not event.get("event_id"):
                            logger.warning("Skipping message %s -- no event_id", msg_id)
                            r.xack(config.input_stream, config.consumer_group, msg_id)
                            continue

                        insert_event(conn, event)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        total_stored += 1

                        if total_stored % 100 == 0:
                            logger.info("Stored %d events", total_stored)

                    except Exception:
                        logger.error("Failed to store event %s", msg_id, exc_info=True)
                        total_errors += 1
                        # Re-establish DB connection on error
                        try:
                            conn.close()
                        except Exception:
                            pass
                        conn = get_connection(config)

        except Exception:
            logger.error("Consumer loop error", exc_info=True)

    logger.info("Shutting down -- stored=%d errors=%d", total_stored, total_errors)
    try:
        conn.close()
    except Exception:
        pass
    close_connector()


if __name__ == "__main__":
    main()
