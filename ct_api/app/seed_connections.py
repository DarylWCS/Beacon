"""Idempotent one-time seed: create *-default connections from current env
values and repoint existing feeds that have no connection id yet."""
import os
import logging

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.crypto import encrypt_secrets
from app.models.connection import Connection
from app.models.batch_feed import BatchFeed

logger = logging.getLogger(__name__)


def parse_db2_dsn(dsn: str) -> dict:
    kv = {}
    for part in dsn.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k.strip().upper()] = v.strip()
    return {
        "database": kv.get("DATABASE", ""),
        "host": kv.get("HOSTNAME", ""),
        "port": kv.get("PORT", ""),
        "user": kv.get("UID", ""),
        "password": kv.get("PWD", ""),
    }


def _defaults_from_env() -> list[dict]:
    out: list[dict] = []

    dsn = os.getenv("DB2_DSN", "")
    if dsn:
        p = parse_db2_dsn(dsn)
        pw = p.pop("password", "")
        out.append({"name": "db2-default", "conn_type": "db2", "params": p, "secrets": {"password": pw}})

    if os.getenv("CLOUD_SQL_INSTANCE"):
        out.append({"name": "postgres-default", "conn_type": "postgres",
                    "params": {"instance": os.getenv("CLOUD_SQL_INSTANCE", ""),
                               "db": os.getenv("DB_DATA_NAME", "ct_data"),
                               "user": os.getenv("DB_USER", "csnx")},
                    "secrets": {"password": os.getenv("DB_PASSWORD", "")}})

    if os.getenv("CLICKHOUSE_HOST"):
        out.append({"name": "clickhouse-default", "conn_type": "clickhouse",
                    "params": {"host": os.getenv("CLICKHOUSE_HOST", ""),
                               "port": os.getenv("CLICKHOUSE_PORT", "8123"),
                               "user": os.getenv("CLICKHOUSE_USER", ""),
                               "database": os.getenv("CLICKHOUSE_DATABASE", "default"),
                               "secure": os.getenv("CLICKHOUSE_SECURE", "false").lower() == "true"},
                    "secrets": {"password": os.getenv("CLICKHOUSE_PASSWORD", "")}})

    if os.getenv("SNOWFLAKE_ACCOUNT"):
        out.append({"name": "snowflake-default", "conn_type": "snowflake",
                    "params": {"account": os.getenv("SNOWFLAKE_ACCOUNT", ""),
                               "user": os.getenv("SNOWFLAKE_USER", ""),
                               "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE", "CT_INGEST_WH"),
                               "role": os.getenv("SNOWFLAKE_ROLE", "CT_INGEST_ROLE"),
                               "database": os.getenv("SNOWFLAKE_SNAPSHOT_DATABASE", "ct_snapshots"),
                               "private_key_path": os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH", "")},
                    "secrets": {"passphrase": os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", "")}})
    return out


async def seed_connections(session: AsyncSession) -> None:
    existing = (await session.execute(select(func.count(Connection.id)))).scalar()
    if existing:
        return  # already seeded / operator-managed

    by_type: dict[str, str] = {}
    for d in _defaults_from_env():
        conn = Connection(name=d["name"], conn_type=d["conn_type"], params=d["params"],
                          secrets_encrypted=encrypt_secrets(d["secrets"]), enabled=True)
        session.add(conn)
        await session.flush()
        by_type[d["conn_type"]] = conn.id
        logger.info("Seeded connection %s (%s)", d["name"], d["conn_type"])

    feeds = (await session.execute(select(BatchFeed))).scalars().all()
    for feed in feeds:
        if not feed.source_connection_id and feed.source_type in by_type:
            feed.source_connection_id = by_type[feed.source_type]
        if not feed.target_connection_id and feed.target_type in by_type:
            feed.target_connection_id = by_type[feed.target_type]
    await session.commit()
