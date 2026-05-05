"""EventSink Protocol — common interface for event-store persistence backends.

Every implementation must be idempotent on event_id: a redelivered batch
(same event_ids) must not produce duplicate rows.
"""

from typing import Protocol


class EventSink(Protocol):
    """Persistence target for events from the Redis stream."""

    def ensure_ready(self) -> None:
        """Create tables/indexes/etc. as needed. Idempotent. Called once at startup."""
        ...

    def write_batch(self, events: list[dict]) -> None:
        """Write a batch of events. Must be idempotent w.r.t. event_id."""
        ...

    def close(self) -> None:
        """Release resources (DB connections, etc.). Idempotent."""
        ...
