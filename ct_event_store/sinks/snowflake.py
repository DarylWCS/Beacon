"""SnowflakeSink — Snowflake persistence for events. Connects via
snowflake-connector-python with key-pair (preferred) or username/password auth."""

import json
import logging
from pathlib import Path

import snowflake.connector

logger = logging.getLogger(__name__)


_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id     VARCHAR(64)  NOT NULL,
    event_type   VARCHAR(100) NOT NULL,
    timestamp    TIMESTAMP_NTZ NOT NULL,
    source       VARCHAR(100),
    data         VARIANT      NOT NULL,
    ingested_at  TIMESTAMP_NTZ NOT NULL DEFAULT CURRENT_TIMESTAMP(),
    PRIMARY KEY (event_id)
)
""".strip()


def _load_private_key_bytes(path: str, passphrase: str) -> bytes:
    """Load a PKCS#8 private key from disk and return its DER-encoded form
    suitable for snowflake-connector-python's `private_key` parameter."""
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives import serialization

    pem_data = Path(path).read_bytes()
    p_pass = passphrase.encode() if passphrase else None
    pkey = serialization.load_pem_private_key(
        pem_data, password=p_pass, backend=default_backend()
    )
    return pkey.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


class SnowflakeSink:
    """Snowflake sink with idempotent batched MERGE."""

    def __init__(self, config):
        self._config = config
        self._conn = self._connect()

    def _connect(self):
        cfg = self._config
        if not cfg.snowflake_account:
            raise RuntimeError("SNOWFLAKE_ACCOUNT is not set")
        if not cfg.snowflake_user:
            raise RuntimeError("SNOWFLAKE_USER is not set")

        kwargs = dict(
            account=cfg.snowflake_account,
            user=cfg.snowflake_user,
            warehouse=cfg.snowflake_warehouse,
            database=cfg.snowflake_database,
            schema=cfg.snowflake_schema,
            role=cfg.snowflake_role,
            client_session_keep_alive=True,
        )

        if cfg.snowflake_private_key_path:
            kwargs["private_key"] = _load_private_key_bytes(
                cfg.snowflake_private_key_path,
                cfg.snowflake_private_key_passphrase,
            )
            logger.info("Connecting to Snowflake via key-pair auth (user=%s)", cfg.snowflake_user)
        elif cfg.snowflake_password:
            kwargs["password"] = cfg.snowflake_password
            logger.info("Connecting to Snowflake via password auth (user=%s)", cfg.snowflake_user)
        else:
            raise RuntimeError(
                "Snowflake auth not configured: set SNOWFLAKE_PRIVATE_KEY_PATH or SNOWFLAKE_PASSWORD"
            )

        return snowflake.connector.connect(**kwargs)

    def ensure_ready(self) -> None:
        cursor = self._conn.cursor()
        try:
            cursor.execute(_CREATE_TABLE_SQL)
            self._conn.commit()
            logger.info("Events table ready (Snowflake)")
        finally:
            cursor.close()

    def write_batch(self, events: list[dict]) -> None:
        if not events:
            return
        cursor = self._conn.cursor()
        try:
            row_placeholders = ",".join("(%s, %s, %s, %s, %s)" for _ in events)
            sql = (
                "MERGE INTO events AS e "
                "USING ("
                "  SELECT "
                "    event_id, "
                "    event_type, "
                "    timestamp::TIMESTAMP_NTZ AS timestamp, "
                "    source, "
                "    PARSE_JSON(data_json) AS data "
                f"  FROM VALUES {row_placeholders} "
                "       AS t(event_id, event_type, timestamp, source, data_json) "
                ") AS s "
                "ON e.event_id = s.event_id "
                "WHEN NOT MATCHED THEN "
                "  INSERT (event_id, event_type, timestamp, source, data) "
                "  VALUES (s.event_id, s.event_type, s.timestamp, s.source, s.data)"
            )
            params: list = []
            for e in events:
                params.extend([
                    e["event_id"],
                    e["event_type"],
                    e["timestamp"],
                    e.get("source"),
                    json.dumps(e),
                ])
            cursor.execute(sql, params)
            self._conn.commit()
        except Exception:
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass
