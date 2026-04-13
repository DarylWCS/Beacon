# Event Pipeline Workers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build two Redis stream consumers -- one that stores all events in PostgreSQL (`ct_events`), one that updates accumulator running totals in PostgreSQL (`ct_data`) -- and update the accumulator model to support multiple event sources.

**Architecture:** Two independent Python services consume from the same Redis stream using separate consumer groups. Both connect to Cloud SQL via the Cloud SQL Python Connector (same pattern as ct-api). The accumulator service loads its config from ct-api. The accumulator model in ct-api is updated to replace `source_field` with `event_sources` (a list of `{event_type, field}` pairs).

**Tech Stack:** Python 3.12, redis, psycopg2 (sync), cloud-sql-python-connector, requests, Docker Compose

**Spec:** `docs/superpowers/specs/2026-04-13-event-pipeline-workers-design.md`

---

## File Map

### New directories

| Directory | Purpose |
|-----------|---------|
| `ct_event_store/` | Event store service -- stores all events to PostgreSQL |
| `ct_accumulator/` | Accumulator service -- updates running totals in PostgreSQL |

### New files

| File | Responsibility |
|------|---------------|
| `ct_event_store/config.py` | Environment-based settings (dataclass) |
| `ct_event_store/db.py` | Cloud SQL connection via Connector + psycopg2 |
| `ct_event_store/store.py` | Table creation + event insert logic |
| `ct_event_store/service.py` | Entry point: Redis consumer loop -> store |
| `ct_event_store/requirements.txt` | Python dependencies |
| `ct_event_store/Dockerfile` | Container image |
| `ct_accumulator/config.py` | Environment-based settings (dataclass) |
| `ct_accumulator/db.py` | Cloud SQL connection via Connector + psycopg2 |
| `ct_accumulator/accumulator.py` | Table creation + upsert logic per accumulator type |
| `ct_accumulator/mapping_loader.py` | Load accumulator configs from ct-api, build event_type index |
| `ct_accumulator/service.py` | Entry point: Redis consumer loop -> accumulator updates |
| `ct_accumulator/requirements.txt` | Python dependencies |
| `ct_accumulator/Dockerfile` | Container image |

### Modified files

| File | Change |
|------|--------|
| `ct_api/app/models/accumulator.py` | Replace `source_field` with `event_sources` (JSON) |
| `ct_api/app/schemas/accumulator.py` | Update Pydantic schemas for `event_sources` |
| `docker-compose.yml` | Add `ct-event-store` and `ct-accumulator` services |

---

### Task 1: Update accumulator model in ct-api

**Files:**
- Modify: `ct_api/app/models/accumulator.py`
- Modify: `ct_api/app/schemas/accumulator.py`

- [ ] **Step 1: Update the SQLAlchemy model**

Replace the `source_field` column with `event_sources` in `ct_api/app/models/accumulator.py`. The full file should be:

```python
from sqlalchemy import String, JSON
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin, gen_uuid


class Accumulator(Base, TimestampMixin):
    __tablename__ = "accumulators"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # COUNT, SUM, AVG, MIN, MAX, LAST, RATE, DISTINCT
    event_sources: Mapped[list] = mapped_column(JSON, default=list)  # [{event_type, field}]
    filter: Mapped[str] = mapped_column(String(500), default="")
    group_by: Mapped[list] = mapped_column(JSON, default=list)
```

- [ ] **Step 2: Update the Pydantic schemas**

Replace `source_field` with `event_sources` in `ct_api/app/schemas/accumulator.py`. The full file should be:

```python
from pydantic import BaseModel
from datetime import datetime


class EventSource(BaseModel):
    event_type: str
    field: str


class AccumulatorBase(BaseModel):
    id: str
    display_name: str
    type: str
    event_sources: list[EventSource] = []
    filter: str = ""
    group_by: list[str] = []


class AccumulatorCreate(AccumulatorBase):
    pass


class AccumulatorUpdate(BaseModel):
    display_name: str | None = None
    type: str | None = None
    event_sources: list[EventSource] | None = None
    filter: str | None = None
    group_by: list[str] | None = None


class AccumulatorResponse(AccumulatorBase):
    created_at: datetime
    updated_at: datetime | None

    model_config = {"from_attributes": True}
```

- [ ] **Step 3: Apply the schema change to Cloud SQL**

The app uses `create_all` on startup, but since the table already exists with a `source_field` column, we need to alter it manually. Connect via Cloud SQL Proxy and run:

```bash
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
```

Then in another terminal:

```bash
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d ct_config -c "
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS event_sources JSONB DEFAULT '[]';
ALTER TABLE accumulators DROP COLUMN IF EXISTS source_field;
"
```

- [ ] **Step 4: Rebuild and restart ct-api container**

```bash
docker compose up -d --build ct-api
```

- [ ] **Step 5: Verify the API returns the new field**

```bash
curl -s http://localhost:8001/api/v1/accumulators | python -m json.tool | head -20
```

Expected: accumulators now have `event_sources` (list) instead of `source_field`.

- [ ] **Step 6: Commit**

```bash
git add ct_api/app/models/accumulator.py ct_api/app/schemas/accumulator.py
git commit -m "feat: replace source_field with event_sources on accumulator model"
```

---

### Task 2: Create ct_event_store service

**Files:**
- Create: `ct_event_store/config.py`
- Create: `ct_event_store/db.py`
- Create: `ct_event_store/store.py`
- Create: `ct_event_store/service.py`
- Create: `ct_event_store/requirements.txt`
- Create: `ct_event_store/Dockerfile`

- [ ] **Step 1: Create `ct_event_store/requirements.txt`**

```
redis>=5.0.0
cloud-sql-python-connector>=1.12.0
pg8000>=1.31.0
python-dotenv>=1.0.0
```

Note: `pg8000` is a pure-Python PostgreSQL driver that works with `cloud-sql-python-connector` without needing system-level `libpq`. This avoids the need to install `libpq-dev` in the Docker image (which `psycopg2` requires).

- [ ] **Step 2: Create `ct_event_store/config.py`**

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "event-store"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_events"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
```

- [ ] **Step 3: Create `ct_event_store/db.py`**

```python
"""Cloud SQL connection using the Python Connector + pg8000."""

import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)

_connector: Connector | None = None


def get_connection(config):
    """Get a pg8000 connection to Cloud SQL."""
    global _connector
    if _connector is None:
        _connector = Connector()

    conn = _connector.connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_name,
    )
    return conn


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
```

- [ ] **Step 4: Create `ct_event_store/store.py`**

```python
"""Event storage -- creates table and inserts events."""

import json
import logging

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id SERIAL PRIMARY KEY,
    event_id TEXT UNIQUE NOT NULL,
    event_type TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    data JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
"""

CREATE_INDEXES_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_events_event_type ON events (event_type);",
    "CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events (timestamp);",
]

INSERT_SQL = """
INSERT INTO events (event_id, event_type, timestamp, data)
VALUES (%s, %s, %s, %s)
ON CONFLICT (event_id) DO NOTHING;
"""


def ensure_table(conn):
    """Create the events table and indexes if they don't exist."""
    cursor = conn.cursor()
    cursor.execute(CREATE_TABLE_SQL)
    for idx_sql in CREATE_INDEXES_SQL:
        cursor.execute(idx_sql)
    conn.commit()
    cursor.close()
    logger.info("Events table ready")


def insert_event(conn, event: dict):
    """Insert a single event into the events table."""
    cursor = conn.cursor()
    cursor.execute(
        INSERT_SQL,
        (
            event["event_id"],
            event["event_type"],
            event["timestamp"],
            json.dumps(event),
        ),
    )
    conn.commit()
    cursor.close()
```

- [ ] **Step 5: Create `ct_event_store/service.py`**

```python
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
```

- [ ] **Step 6: Create `ct_event_store/Dockerfile`**

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py .

CMD ["python", "service.py"]
```

- [ ] **Step 7: Commit**

```bash
git add ct_event_store/
git commit -m "feat: add event store service -- stores all events from Redis to PostgreSQL"
```

---

### Task 3: Create ct_accumulator service

**Files:**
- Create: `ct_accumulator/config.py`
- Create: `ct_accumulator/db.py`
- Create: `ct_accumulator/accumulator.py`
- Create: `ct_accumulator/mapping_loader.py`
- Create: `ct_accumulator/service.py`
- Create: `ct_accumulator/requirements.txt`
- Create: `ct_accumulator/Dockerfile`

- [ ] **Step 1: Create `ct_accumulator/requirements.txt`**

```
redis>=5.0.0
requests>=2.32.0
cloud-sql-python-connector>=1.12.0
pg8000>=1.31.0
python-dotenv>=1.0.0
```

- [ ] **Step 2: Create `ct_accumulator/config.py`**

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379"))
    input_stream: str = field(default_factory=lambda: os.getenv("INPUT_STREAM", "ct.events"))
    consumer_group: str = field(default_factory=lambda: os.getenv("CONSUMER_GROUP", "accumulator"))
    consumer_name: str = field(default_factory=lambda: os.getenv("CONSUMER_NAME", "worker-1"))

    ct_api_url: str = field(default_factory=lambda: os.getenv("CT_API_URL", "http://localhost:8001/api/v1"))
    mapping_refresh_interval_s: int = field(default_factory=lambda: int(os.getenv("MAPPING_REFRESH_INTERVAL_S", "30")))

    cloud_sql_instance: str = field(default_factory=lambda: os.getenv("CLOUD_SQL_INSTANCE", "csnx-test:us-central1:prodbox"))
    db_name: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_data"))
    db_user: str = field(default_factory=lambda: os.getenv("DB_USER", "csnx"))
    db_password: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", ""))
```

- [ ] **Step 3: Create `ct_accumulator/db.py`**

```python
"""Cloud SQL connection using the Python Connector + pg8000."""

import logging
from google.cloud.sql.connector import Connector

logger = logging.getLogger(__name__)

_connector: Connector | None = None


def get_connection(config):
    """Get a pg8000 connection to Cloud SQL."""
    global _connector
    if _connector is None:
        _connector = Connector()

    conn = _connector.connect(
        config.cloud_sql_instance,
        "pg8000",
        user=config.db_user,
        password=config.db_password,
        db=config.db_name,
    )
    return conn


def close_connector():
    global _connector
    if _connector is not None:
        _connector.close()
        _connector = None
```

- [ ] **Step 4: Create `ct_accumulator/mapping_loader.py`**

This loads accumulator configs from ct-api and builds an index from event_type to a list of `(accumulator_id, accumulator_type, field, filter, group_by)` tuples.

```python
"""Loads accumulator configs from the CT Config API and builds an event_type index."""

import logging
import time
import threading
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)


@dataclass
class AccumulatorMapping:
    accumulator_id: str
    accumulator_type: str  # COUNT, SUM, AVG, MIN, MAX, LAST, DISTINCT
    field: str  # which field to extract from the event data
    filter_expr: str = ""
    group_by: list[str] = field(default_factory=list)


# event_type -> list of AccumulatorMapping
AccumulatorIndex = dict[str, list[AccumulatorMapping]]


def _build_index(accumulators: list[dict]) -> AccumulatorIndex:
    """Build an index from event_type to accumulator mappings."""
    index: AccumulatorIndex = {}
    for acc in accumulators:
        for source in acc.get("event_sources", []):
            event_type = source["event_type"]
            mapping = AccumulatorMapping(
                accumulator_id=acc["id"],
                accumulator_type=acc["type"],
                field=source["field"],
                filter_expr=acc.get("filter", ""),
                group_by=acc.get("group_by", []),
            )
            index.setdefault(event_type, []).append(mapping)
    return index


class AccumulatorLoader:
    """Fetches accumulator configs from the API and maintains an event_type index."""

    def __init__(self, api_url: str, refresh_interval_s: int = 30):
        self._api_url = api_url.rstrip("/")
        self._refresh_interval_s = refresh_interval_s
        self._index: AccumulatorIndex = {}
        self._last_refresh: float = 0
        self._lock = threading.Lock()

    def refresh(self) -> None:
        """Fetch accumulators from the API and rebuild the index."""
        url = f"{self._api_url}/accumulators"
        try:
            resp = requests.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            index = _build_index(data)

            with self._lock:
                self._index = index
                self._last_refresh = time.monotonic()

            total_mappings = sum(len(v) for v in index.values())
            logger.info(
                "Loaded %d accumulators (%d event_type mappings)",
                len(data), total_mappings,
            )
        except Exception:
            logger.exception("Failed to refresh accumulators from %s", url)

    def refresh_if_stale(self) -> None:
        """Refresh if the configured interval has elapsed."""
        if time.monotonic() - self._last_refresh >= self._refresh_interval_s:
            self.refresh()

    def lookup(self, event_type: str) -> list[AccumulatorMapping]:
        """Look up accumulator mappings for a given event_type."""
        self.refresh_if_stale()
        with self._lock:
            return self._index.get(event_type, [])
```

- [ ] **Step 5: Create `ct_accumulator/accumulator.py`**

```python
"""Accumulator value storage -- table creation and upsert logic."""

import json
import logging

logger = logging.getLogger(__name__)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS accumulator_values (
    id SERIAL PRIMARY KEY,
    accumulator_id TEXT NOT NULL,
    group_key JSONB NOT NULL DEFAULT '{}',
    value DOUBLE PRECISION NOT NULL DEFAULT 0,
    count BIGINT NOT NULL DEFAULT 0,
    distinct_values JSONB DEFAULT '[]',
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (accumulator_id, group_key)
);
"""

CREATE_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_accval_accumulator_id ON accumulator_values (accumulator_id);"


def ensure_table(conn):
    """Create the accumulator_values table if it doesn't exist."""
    cursor = conn.cursor()
    cursor.execute(CREATE_TABLE_SQL)
    cursor.execute(CREATE_INDEX_SQL)
    conn.commit()
    cursor.close()
    logger.info("Accumulator values table ready")


def _build_group_key(event_data: dict, group_by: list[str]) -> str:
    """Build a JSON group key from the event data and group_by fields."""
    if not group_by:
        return "{}"
    key = {dim: event_data.get(dim) for dim in group_by}
    return json.dumps(key, sort_keys=True)


def upsert_accumulator(conn, accumulator_id: str, acc_type: str, value: float, group_key: str):
    """Upsert an accumulator value based on the accumulator type."""
    cursor = conn.cursor()

    if acc_type == "COUNT":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, 1, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + 1,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key),
        )

    elif acc_type == "SUM":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "AVG":
        # Store running sum in value, count separately. AVG = value / count.
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = accumulator_values.value + EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "MIN":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = LEAST(accumulator_values.value, EXCLUDED.value),
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "MAX":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = GREATEST(accumulator_values.value, EXCLUDED.value),
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "LAST":
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, updated_at)
               VALUES (%s, %s::jsonb, %s, 1, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = EXCLUDED.value,
                   count = accumulator_values.count + 1,
                   updated_at = NOW()""",
            (accumulator_id, group_key, value),
        )

    elif acc_type == "DISTINCT":
        # First try to insert. On conflict, check if value is new.
        cursor.execute(
            """INSERT INTO accumulator_values (accumulator_id, group_key, value, count, distinct_values, updated_at)
               VALUES (%s, %s::jsonb, 1, 1, %s::jsonb, NOW())
               ON CONFLICT (accumulator_id, group_key) DO UPDATE
               SET value = CASE
                       WHEN NOT (accumulator_values.distinct_values @> %s::jsonb)
                       THEN accumulator_values.value + 1
                       ELSE accumulator_values.value
                   END,
                   count = accumulator_values.count + 1,
                   distinct_values = CASE
                       WHEN NOT (accumulator_values.distinct_values @> %s::jsonb)
                       THEN accumulator_values.distinct_values || %s::jsonb
                       ELSE accumulator_values.distinct_values
                   END,
                   updated_at = NOW()""",
            (
                accumulator_id, group_key,
                json.dumps([value]),  # initial distinct_values
                json.dumps([value]),  # check contains
                json.dumps([value]),  # check contains (for CASE)
                json.dumps([value]),  # append
            ),
        )

    conn.commit()
    cursor.close()


def process_event(conn, event_data: dict, accumulator_id: str, acc_type: str, field_name: str, group_by: list[str]):
    """Process a single event for one accumulator: extract value, build group key, upsert."""
    group_key = _build_group_key(event_data, group_by)

    if acc_type == "COUNT":
        upsert_accumulator(conn, accumulator_id, acc_type, 0, group_key)
        return

    raw_value = event_data.get(field_name)
    if raw_value is None:
        logger.debug("Field '%s' not found in event data for accumulator '%s'", field_name, accumulator_id)
        return

    try:
        value = float(raw_value)
    except (ValueError, TypeError):
        if acc_type == "DISTINCT":
            value = raw_value  # DISTINCT can track non-numeric values
        else:
            logger.warning("Cannot convert field '%s' value %r to float for accumulator '%s'", field_name, raw_value, accumulator_id)
            return

    upsert_accumulator(conn, accumulator_id, acc_type, value, group_key)
```

- [ ] **Step 6: Create `ct_accumulator/service.py`**

```python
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
```

- [ ] **Step 7: Create `ct_accumulator/Dockerfile`**

```dockerfile
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py .

CMD ["python", "service.py"]
```

- [ ] **Step 8: Commit**

```bash
git add ct_accumulator/
git commit -m "feat: add accumulator service -- updates running totals from Redis events"
```

---

### Task 4: Update docker-compose.yml

**Files:**
- Modify: `docker-compose.yml`

- [ ] **Step 1: Add ct-event-store and ct-accumulator services**

Add these two service blocks to `docker-compose.yml`, after the existing `cdc-service`:

```yaml
  ct-event-store:
    build:
      context: ./ct_event_store
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
    environment:
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.events
      CLOUD_SQL_INSTANCE: csnx-test:us-central1:prodbox
      DB_NAME: ct_events
      DB_USER: csnx
      DB_PASSWORD: ${DB_PASSWORD}
      GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json
    volumes:
      - ./csnx-test-42670ac109b3.json:/app/credentials.json:ro
    restart: unless-stopped

  ct-accumulator:
    build:
      context: ./ct_accumulator
      dockerfile: Dockerfile
    depends_on:
      redis:
        condition: service_healthy
      ct-api:
        condition: service_healthy
    environment:
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.events
      CT_API_URL: http://ct-api:8001/api/v1
      MAPPING_REFRESH_INTERVAL_S: "30"
      CLOUD_SQL_INSTANCE: csnx-test:us-central1:prodbox
      DB_NAME: ct_data
      DB_USER: csnx
      DB_PASSWORD: ${DB_PASSWORD}
      GOOGLE_APPLICATION_CREDENTIALS: /app/credentials.json
    volumes:
      - ./csnx-test-42670ac109b3.json:/app/credentials.json:ro
    restart: unless-stopped
```

- [ ] **Step 2: Commit**

```bash
git add docker-compose.yml
git commit -m "feat: add event-store and accumulator services to docker-compose"
```

---

### Task 5: Create Cloud SQL databases and deploy

- [ ] **Step 1: Create the two new databases on Cloud SQL**

Connect via Cloud SQL Proxy:

```bash
cloud-sql-proxy csnx-test:us-central1:prodbox --port=5555
```

Then create the databases:

```bash
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d postgres -c "CREATE DATABASE ct_events;"
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d postgres -c "CREATE DATABASE ct_data;"
```

If the `csnx` user doesn't have `CREATEDB` privilege, use the `postgres` superuser or run via the GCP Console SQL page.

- [ ] **Step 2: Apply the accumulator model migration**

```bash
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d ct_config -c "
ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS event_sources JSONB DEFAULT '[]';
ALTER TABLE accumulators DROP COLUMN IF EXISTS source_field;
"
```

- [ ] **Step 3: Bring down and rebuild all services**

```bash
docker compose down
docker compose up -d --build
```

- [ ] **Step 4: Verify all 6 containers are running**

```bash
docker compose ps
```

Expected: 6 services -- redis (healthy), ct-api (healthy), ct-config (up), cdc-service (up), ct-event-store (up), ct-accumulator (up).

- [ ] **Step 5: Check event store logs**

```bash
docker compose logs ct-event-store --tail 10
```

Expected: "Events table ready" and "Event Store Service started -- consuming from 'ct.events'"

- [ ] **Step 6: Check accumulator service logs**

```bash
docker compose logs ct-accumulator --tail 10
```

Expected: "Accumulator values table ready", accumulator config loaded, and "Accumulator Service started -- consuming from 'ct.events'"

- [ ] **Step 7: Trigger a test event and verify end-to-end**

Make a change in DB2 that triggers a CDC mapping. Then verify:

```bash
# Check event was stored
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d ct_events -c "SELECT event_type, timestamp, event_id FROM events ORDER BY created_at DESC LIMIT 5;"

# Check accumulator values (if any accumulators are configured with event_sources)
PGPASSWORD='qdi>v,zg_u%B7bIt' psql -h localhost -p 5555 -U csnx -d ct_data -c "SELECT * FROM accumulator_values;"
```
