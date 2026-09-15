"""TableBuffer -- per-table accumulation with size / age / memory-cap flush rules.

Pure Python, no I/O. The service loop drives it:
  add() each decoded message under its feed id
  ready() -> feed ids to flush now (largest first)
  take(feed_id) -> copy of that table's items; insert; ack; then clear(feed_id)
A failed insert simply does not clear, so the rows are retried on the next ready().
"""

import time
from typing import Callable


class TableBuffer:
    def __init__(
        self,
        table_batch_rows: int,
        flush_interval_s: float,
        max_buffered_rows: int,
        now: Callable[[], float] = time.monotonic,
    ):
        if table_batch_rows <= 0 or flush_interval_s <= 0 or max_buffered_rows <= 0:
            raise ValueError("table_batch_rows, flush_interval_s and max_buffered_rows must be positive")
        self.table_batch_rows = table_batch_rows
        self.flush_interval_s = flush_interval_s
        self.max_buffered_rows = max_buffered_rows
        self._now = now
        self._items: dict[str, list[tuple[str, object]]] = {}
        self._first_at: dict[str, float] = {}

    def add(self, feed_id: str, msg_id: str, item: object) -> None:
        bucket = self._items.get(feed_id)
        if bucket is None:
            bucket = self._items[feed_id] = []
            self._first_at[feed_id] = self._now()
        bucket.append((msg_id, item))

    def ready(self, now: float | None = None) -> list[str]:
        """Tables to flush now, largest first.

        A table is due when it holds >= table_batch_rows, or its oldest row has waited
        >= flush_interval_s. If the total across tables has reached max_buffered_rows,
        the largest not-yet-due tables are added until the projected total after the
        flush is back under the cap.
        """
        n = self._now() if now is None else now
        due = [
            fid for fid, items in self._items.items()
            if len(items) >= self.table_batch_rows or n - self._first_at[fid] >= self.flush_interval_s
        ]
        total = self.total()
        if total >= self.max_buffered_rows:
            remaining = total - sum(len(self._items[f]) for f in due)
            for fid in sorted(self._items, key=lambda f: -len(self._items[f])):
                if remaining < self.max_buffered_rows:
                    break
                if fid in due:
                    continue
                due.append(fid)
                remaining -= len(self._items[fid])
        due.sort(key=lambda f: -len(self._items[f]))
        return due

    def take(self, feed_id: str) -> list[tuple[str, object]]:
        return list(self._items.get(feed_id, ()))

    def clear(self, feed_id: str) -> None:
        self._items.pop(feed_id, None)
        self._first_at.pop(feed_id, None)

    def discard_all(self) -> None:
        self._items.clear()
        self._first_at.clear()

    def size(self, feed_id: str) -> int:
        return len(self._items.get(feed_id, ()))

    def sizes(self) -> dict[str, int]:
        return {f: len(items) for f, items in self._items.items()}

    def total(self) -> int:
        return sum(len(items) for items in self._items.values())

    def feed_ids(self) -> list[str]:
        return list(self._items.keys())
