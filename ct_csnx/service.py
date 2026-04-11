"""CDC Transformer service -- consumes CDC streams from Redis and produces CT events."""

import json
import logging
import signal
import sys
import time

import redis

from config import Config
from mapping_loader import MappingLoader
from transformer import transform_debezium_message, DEBEZIUM_OPS, LookupExecutor

logger = logging.getLogger(__name__)

# How long to block on XREADGROUP when no messages are available
READ_BLOCK_MS = 1000


class CDCTransformerService:
    """Consumes from CDC Redis Streams, transforms to CT events, produces to output stream."""

    def __init__(self, config: Config, lookup_executor: LookupExecutor | None = None):
        self._config = config
        self._running = False
        self._lookup_executor = lookup_executor

        self._loader = MappingLoader(
            api_url=config.ct_api_url,
            refresh_interval_s=config.mapping_refresh_interval_s,
        )

        self._redis = redis.from_url(config.redis_url, decode_responses=True)
        self._consumer_group = config.consumer_group
        self._consumer_name = f"{config.consumer_group}-1"
        self._stream_prefix = config.stream_prefix
        self._output_stream = config.output_stream

        self._total_consumed = 0
        self._total_produced = 0
        self._total_skipped = 0
        self._total_errors = 0

        self._streams: list[str] = []

    def _discover_streams(self):
        """Find all Redis streams matching the CDC prefix."""
        cursor = 0
        pattern = f"{self._stream_prefix}.*"
        found = set()
        while True:
            cursor, keys = self._redis.scan(cursor, match=pattern, count=100, _type="stream")
            found.update(keys)
            if cursor == 0:
                break
        self._streams = sorted(found)
        logger.info("Discovered %d CDC streams: %s", len(self._streams), self._streams)

    def _ensure_consumer_groups(self):
        """Create consumer groups on all CDC streams (idempotent)."""
        for stream in self._streams:
            try:
                self._redis.xgroup_create(stream, self._consumer_group, id="0", mkstream=True)
                logger.info("Created consumer group '%s' on %s", self._consumer_group, stream)
            except redis.exceptions.ResponseError as e:
                if "BUSYGROUP" in str(e):
                    pass  # group already exists
                else:
                    raise

    def _extract_source_info(self, debezium_event: dict) -> tuple[str, str, str] | None:
        """Extract (schema, table, operation) from a Debezium event."""
        source = debezium_event.get("source", {})
        schema = source.get("schema", "")
        table = source.get("table", "")
        op_code = debezium_event.get("op", "")
        operation = DEBEZIUM_OPS.get(op_code)

        if not schema or not table or not operation:
            return None
        return (schema, table, operation)

    def run(self) -> None:
        """Start consuming and transforming events."""
        self._running = True

        # Initial mapping load
        self._loader.refresh()
        if not self._loader.mappings:
            logger.warning("No active CDC mappings found -- will retry on next refresh")

        # Discover CDC streams and set up consumer groups
        self._discover_streams()
        self._ensure_consumer_groups()

        logger.info(
            "CDC Transformer started -- consuming from %s.*, producing to %s",
            self._stream_prefix,
            self._output_stream,
        )

        last_discover = time.time()

        try:
            while self._running:
                # Re-discover streams periodically (new tables may appear)
                if time.time() - last_discover > 30:
                    old_count = len(self._streams)
                    self._discover_streams()
                    if len(self._streams) != old_count:
                        self._ensure_consumer_groups()
                    last_discover = time.time()

                if not self._streams:
                    time.sleep(1)
                    continue

                # Read from all streams
                stream_ids = {s: ">" for s in self._streams}
                try:
                    results = self._redis.xreadgroup(
                        self._consumer_group,
                        self._consumer_name,
                        stream_ids,
                        count=100,
                        block=READ_BLOCK_MS,
                    )
                except redis.exceptions.ResponseError as e:
                    if "NOGROUP" in str(e):
                        # A new stream appeared without a group -- re-setup
                        self._ensure_consumer_groups()
                        continue
                    raise

                if not results:
                    continue

                for stream_name, messages in results:
                    for msg_id, fields in messages:
                        self._total_consumed += 1

                        try:
                            raw = fields.get("data", "{}")
                            value = json.loads(raw)
                        except (json.JSONDecodeError, AttributeError):
                            logger.warning("Failed to decode message %s from %s", msg_id, stream_name)
                            self._total_errors += 1
                            self._redis.xack(stream_name, self._consumer_group, msg_id)
                            continue

                        source_info = self._extract_source_info(value)
                        if not source_info:
                            self._total_skipped += 1
                            self._redis.xack(stream_name, self._consumer_group, msg_id)
                            continue

                        schema, table, operation = source_info
                        mappings = self._loader.lookup(schema, table, operation)

                        if not mappings:
                            self._total_skipped += 1
                            self._redis.xack(stream_name, self._consumer_group, msg_id)
                            continue

                        ct_events = transform_debezium_message(value, mappings, self._lookup_executor)

                        for ct_event in ct_events:
                            self._redis.xadd(
                                self._output_stream,
                                {"data": json.dumps(ct_event)},
                            )
                            self._total_produced += 1

                        # Acknowledge the message
                        self._redis.xack(stream_name, self._consumer_group, msg_id)

        except KeyboardInterrupt:
            logger.info("Interrupted")
        finally:
            self.stop()

    def stop(self) -> None:
        """Graceful shutdown."""
        self._running = False
        logger.info(
            "Shutting down -- consumed=%d produced=%d skipped=%d errors=%d",
            self._total_consumed,
            self._total_produced,
            self._total_skipped,
            self._total_errors,
        )


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    )

    config = Config()

    # Set up DB lookup executor if DB2 connection is configured
    lookup_executor = None
    if config.db2_dsn:
        try:
            import ibm_db_dbi
            conn = ibm_db_dbi.connect(config.db2_dsn)
            from lookup_executor import DbLookupExecutor
            lookup_executor = DbLookupExecutor(lambda: conn)
            logger.info("DB2 lookup executor initialized")
        except ImportError:
            logger.warning("ibm_db_dbi not installed -- lookups will be skipped")
        except Exception:
            logger.warning("Failed to connect to DB2 for lookups -- lookups will be skipped", exc_info=True)

    service = CDCTransformerService(config, lookup_executor=lookup_executor)

    def handle_signal(sig, frame):
        logger.info("Received signal %s, stopping...", sig)
        service.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    service.run()


if __name__ == "__main__":
    main()
