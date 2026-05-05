"""EventBuffer — accumulates events until a size or time threshold triggers a flush.

Pure-Python, no I/O. The service loop drives it; the sink performs the actual write.
"""

import time
from typing import Callable


class EventBuffer:
    """Holds (msg_id, event) tuples; tells the caller when to flush.

    Flush triggers (whichever first):
      - size: len(buffer) >= batch_size
      - time: now() - last_flush >= flush_interval_s

    The caller (service loop) is responsible for:
      1. Calling add() for each new event
      2. Periodically calling should_flush() and, if True, take() + sink.write_batch()
      3. On successful write, calling clear() (which also resets the timer)
      4. On failed write, NOT clearing — items will be retried on the next iteration
    """

    def __init__(
        self,
        batch_size: int,
        flush_interval_s: float,
        now: Callable[[], float] = time.monotonic,
    ):
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if flush_interval_s <= 0:
            raise ValueError("flush_interval_s must be positive")
        self.batch_size = batch_size
        self.flush_interval_s = flush_interval_s
        self._now = now
        self._buffer: list[tuple[str, dict]] = []
        self._last_flush: float = now()

    def add(self, msg_id: str, event: dict) -> None:
        self._buffer.append((msg_id, event))

    def should_flush(self, now: float | None = None) -> bool:
        n = self._now() if now is None else now
        if not self._buffer:
            # Size threshold never triggers on empty buffer; time threshold only
            # triggers if time has genuinely elapsed (handles timer-reset tests).
            return n - self._last_flush >= self.flush_interval_s
        if len(self._buffer) >= self.batch_size:
            return True
        if n - self._last_flush >= self.flush_interval_s:
            return True
        return False

    def take(self) -> list[tuple[str, dict]]:
        """Return a copy of the buffer contents. Does NOT clear — call clear()
        explicitly after a successful write."""
        return list(self._buffer)

    def clear(self, now: float | None = None) -> None:
        """Empty the buffer and reset the time threshold."""
        self._buffer.clear()
        self._last_flush = self._now() if now is None else now

    def __len__(self) -> int:
        return len(self._buffer)
