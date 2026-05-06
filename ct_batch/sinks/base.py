"""Sink protocol and registry.

A Sink is a stateful destination-side handler. The runner drives it via:
  open() -> begin_run() -> write_batch() * N -> commit_run() -> close()
or, on failure:
  open() -> begin_run() -> write_batch() * N -> rollback_run() -> close()

Different sinks implement different load_mode semantics. PostgresSink handles
full_refresh (staging swap) and incremental (upsert). SnowflakeSink handles
snapshot_append (delete-today + append).
"""

from datetime import date
from typing import Iterable, Protocol


class RunContext:
    """Per-run state passed between sink calls. Sinks may attach attributes."""

    def __init__(self, snapshot_date: date | None = None) -> None:
        self.snapshot_date = snapshot_date


class Sink(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...

    def begin_run(self, feed, ctx: RunContext) -> None:
        """Prepare for the run. Sink-specific: may create staging table,
        ensure target exists, delete today's snapshot rows, etc."""
        ...

    def write_batch(self, feed, ctx: RunContext, rows: list[dict]) -> int:
        """Write a batch of mapped rows. Returns rows written.
        Sinks should commit per-batch where appropriate (e.g. PostgresSink
        commits after each insert into staging so a crash mid-load leaves
        recoverable state)."""
        ...

    def commit_run(self, feed, ctx: RunContext) -> None:
        """Finalize the run. PostgresSink full_refresh: swap staging into
        target. snapshot_append / incremental: no-op (already committed)."""
        ...

    def rollback_run(self, feed, ctx: RunContext) -> None:
        """Best-effort cleanup on failure. PostgresSink: drop staging if
        present. SnowflakeSink: nothing to undo (deletes already committed)."""
        ...


class SinkRegistry:
    def __init__(self) -> None:
        self._classes: dict[str, type] = {}

    def register(self, target_type: str, cls: type) -> None:
        self._classes[target_type] = cls

    def create(self, target_type: str, config) -> Sink:
        cls = self._classes.get(target_type)
        if cls is None:
            raise ValueError(
                f"Unknown target type: {target_type!r}. Registered: {sorted(self._classes)}"
            )
        return cls(config)

    def known_types(self) -> Iterable[str]:
        return sorted(self._classes)


REGISTRY = SinkRegistry()
