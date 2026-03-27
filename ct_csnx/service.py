"""CDC Transformer service -- consumes Debezium topics and produces CT events."""

import json
import logging
import signal
import sys

from confluent_kafka import Consumer, Producer, KafkaError, KafkaException

from config import Config
from mapping_loader import MappingLoader
from transformer import transform_debezium_message, DEBEZIUM_OPS, LookupExecutor

logger = logging.getLogger(__name__)


class CDCTransformerService:
    """Consumes from Debezium CDC topics, transforms to CT events, produces to output topic."""

    def __init__(self, config: Config, lookup_executor: LookupExecutor | None = None):
        self._config = config
        self._running = False
        self._lookup_executor = lookup_executor

        self._loader = MappingLoader(
            api_url=config.ct_api_url,
            refresh_interval_s=config.mapping_refresh_interval_s,
        )

        self._consumer = Consumer({
            "bootstrap.servers": config.kafka_bootstrap_servers,
            "group.id": config.kafka_group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        })

        self._producer = Producer({
            "bootstrap.servers": config.kafka_bootstrap_servers,
        })

        self._total_consumed = 0
        self._total_produced = 0
        self._total_skipped = 0
        self._total_errors = 0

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

    def _on_delivery(self, err, msg):
        """Producer delivery callback."""
        if err:
            logger.error("Delivery failed for %s: %s", msg.topic(), err)
            self._total_errors += 1
        else:
            self._total_produced += 1

    def run(self) -> None:
        """Start consuming and transforming events."""
        self._running = True

        # Initial mapping load
        self._loader.refresh()
        if not self._loader.mappings:
            logger.warning("No active CDC mappings found -- will retry on next refresh")

        # Subscribe to CDC topics
        topic_pattern = self._config.kafka_cdc_topics
        if "*" in topic_pattern or "?" in topic_pattern:
            # Pattern subscription
            self._consumer.subscribe([f"^{topic_pattern.replace('.', '\\.').replace('*', '.*')}"])
        else:
            self._consumer.subscribe(topic_pattern.split(","))

        logger.info(
            "CDC Transformer started -- consuming from %s, producing to %s",
            topic_pattern,
            self._config.kafka_output_topic,
        )

        try:
            while self._running:
                msg = self._consumer.poll(timeout=1.0)
                if msg is None:
                    continue

                if msg.error():
                    if msg.error().code() in (KafkaError._PARTITION_EOF, KafkaError.UNKNOWN_TOPIC_OR_PART):
                        continue
                    raise KafkaException(msg.error())

                self._total_consumed += 1

                try:
                    value = json.loads(msg.value().decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    logger.warning("Failed to decode message from %s", msg.topic())
                    self._total_errors += 1
                    continue

                # The Debezium message value may be the envelope directly,
                # or wrapped in a payload key (depending on converter config)
                if "payload" in value and "source" in value.get("payload", {}):
                    value = value["payload"]

                source_info = self._extract_source_info(value)
                if not source_info:
                    self._total_skipped += 1
                    continue

                schema, table, operation = source_info
                mappings = self._loader.lookup(schema, table, operation)

                if not mappings:
                    self._total_skipped += 1
                    continue

                ct_events = transform_debezium_message(value, mappings, self._lookup_executor)

                for ct_event in ct_events:
                    self._producer.produce(
                        self._config.kafka_output_topic,
                        key=ct_event.get("event_type", "").encode("utf-8"),
                        value=json.dumps(ct_event).encode("utf-8"),
                        callback=self._on_delivery,
                    )

                # Flush periodically
                self._producer.poll(0)

                # Commit offset
                self._consumer.commit(asynchronous=True)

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
        self._producer.flush(timeout=5)
        self._consumer.close()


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
