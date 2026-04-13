"""Accumulator Service -- consumes events from Redis and updates accumulator values in PostgreSQL."""

import json
import logging
import signal
import sys

import redis

from config import Config
from db import get_connection, close_connector
from accumulator import ensure_table, process_event
from mapping_loader import AccumulatorLoader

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

    # Load accumulator configs from ct-api
    loader = AccumulatorLoader(
        api_url=config.ct_api_url,
        refresh_interval_s=config.mapping_refresh_interval_s,
    )
    loader.refresh()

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

    logger.info("Accumulator Service started -- consuming from '%s'", config.input_stream)

    total_processed = 0
    total_updates = 0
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
                        event_type = event.get("event_type")
                        event_data = event.get("data", {})

                        if not event_type:
                            r.xack(config.input_stream, config.consumer_group, msg_id)
                            continue

                        # Find matching accumulators
                        mappings = loader.lookup(event_type)

                        for mapping in mappings:
                            try:
                                process_event(
                                    conn,
                                    event_data,
                                    mapping.accumulator_id,
                                    mapping.accumulator_type,
                                    mapping.field,
                                    mapping.group_by,
                                )
                                total_updates += 1
                            except Exception:
                                logger.error(
                                    "Failed to update accumulator '%s'",
                                    mapping.accumulator_id,
                                    exc_info=True,
                                )
                                total_errors += 1
                                # Re-establish DB connection
                                try:
                                    conn.close()
                                except Exception:
                                    pass
                                conn = get_connection(config)

                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        total_processed += 1

                        if total_processed % 100 == 0:
                            logger.info(
                                "Processed %d events, %d accumulator updates",
                                total_processed, total_updates,
                            )

                    except Exception:
                        logger.error("Failed to process message %s", msg_id, exc_info=True)
                        total_errors += 1

        except Exception:
            logger.error("Consumer loop error", exc_info=True)

    logger.info(
        "Shutting down -- processed=%d updates=%d errors=%d",
        total_processed, total_updates, total_errors,
    )
    try:
        conn.close()
    except Exception:
        pass
    close_connector()


if __name__ == "__main__":
    main()
