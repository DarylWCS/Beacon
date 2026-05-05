"""ct-entity worker service. Consumes ct.events and applies column-update rules
to entity rows in the ct_data Postgres database."""

import json
import logging
import signal
from collections import defaultdict
from functools import partial

import redis

from config import Config
from db import get_connection, close_connector
from entity_store import ensure_table, update_entity
from rule_engine import apply_rules_to_data, compose_entity_key
from tracker_loader import TrackerLoader

logger = logging.getLogger(__name__)


def _delivery_count(r: redis.Redis, stream: str, group: str, msg_id: str) -> int:
    """Return how many times a particular message has been delivered to this group.

    XPENDING <stream> <group> IDLE 0 <id> <id> 1 returns
    [[id, consumer, idle_ms, delivery_count]]."""
    try:
        rows = r.execute_command("XPENDING", stream, group, "IDLE", "0", msg_id, msg_id, "1")
        if rows:
            return int(rows[0][3])
    except Exception:
        logger.exception("XPENDING lookup failed for %s", msg_id)
    return 0


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()

    # DB
    conn = get_connection(config)
    ensure_table(conn)

    # Tracker config
    loader = TrackerLoader(api_url=config.ct_api_url, refresh_interval_s=config.tracker_refresh_interval_s)
    loader.refresh()

    # Redis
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

    logger.info("ct-entity service started -- consuming from '%s'", config.input_stream)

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
                block=2000,
            )
            if not messages:
                continue

            for stream_name, entries in messages:
                for msg_id, msg_data in entries:
                    try:
                        event = json.loads(msg_data.get("data", "{}"))
                    except json.JSONDecodeError:
                        logger.warning("Invalid JSON in message %s; XACK to drop", msg_id)
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue

                    event_type = event.get("event_type")
                    if not event_type:
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        continue

                    bindings = loader.lookup(event_type)
                    if not bindings:
                        r.xack(config.input_stream, config.consumer_group, msg_id)
                        total_processed += 1
                        continue

                    # Group bindings by entity_key resolution + tracker so we do
                    # one DB transaction per (tracker, entity_key).
                    work_units: dict[tuple[str, str], list] = defaultdict(list)
                    binding_lookup: dict[str, object] = {}
                    for binding in bindings:
                        entity_key = compose_entity_key(event, binding.key_fields, binding.key_separator)
                        if entity_key is None:
                            logger.debug(
                                "Skipping event (tracker=%s): one or more of key_fields %r missing/empty",
                                binding.tracker_id, binding.key_fields,
                            )
                            continue
                        key = (binding.tracker_id, entity_key)
                        work_units[key].extend(binding.rules_for_event)
                        binding_lookup[binding.tracker_id] = binding

                    # Apply each work unit in its own transaction.
                    poison = False
                    for (tracker_id, entity_key), rules in work_units.items():
                        binding = binding_lookup[tracker_id]
                        try:
                            update_entity(
                                conn,
                                tracker_id,
                                entity_key,
                                partial(apply_rules_to_data,
                                        event=event,
                                        rules=rules,
                                        columns_by_name=binding.columns_by_name),
                            )
                            total_updates += 1
                        except Exception:
                            logger.exception(
                                "DB update failed for tracker=%s entity=%s; not XACKing",
                                tracker_id, entity_key,
                            )
                            total_errors += 1
                            # Reconnect on DB error to recover from broken connections
                            try:
                                conn.close()
                            except Exception:
                                pass
                            conn = get_connection(config)
                            poison = True
                            break

                    if poison:
                        # Check redelivery count and drop if over threshold
                        if _delivery_count(r, config.input_stream, config.consumer_group, msg_id) >= config.poison_redelivery_threshold:
                            logger.error(
                                "Poison message %s exceeded redelivery threshold (%d); ACKing to drop. Event: %s",
                                msg_id, config.poison_redelivery_threshold, event,
                            )
                            r.xack(config.input_stream, config.consumer_group, msg_id)
                        # otherwise leave message un-ACKed so it redelivers
                        continue

                    r.xack(config.input_stream, config.consumer_group, msg_id)
                    total_processed += 1

                    if total_processed % 100 == 0:
                        logger.info(
                            "Processed %d events, %d entity updates, %d errors",
                            total_processed, total_updates, total_errors,
                        )

        except Exception:
            logger.exception("Consumer loop error")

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
