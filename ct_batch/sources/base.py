"""Source protocol and registry.

A Source is a stateful connection-holder that yields rows for a given feed.
New source types (REST, S3, Postgres, etc.) implement this and register in
sources/__init__.py.
"""

from typing import Protocol, Iterator, Iterable


class Source(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...

    def discover_columns(self, source_config: dict) -> list[dict]:
        """Return [{name, type, nullable}] for the source object — used by the UI."""
        ...

    def fetch(
        self,
        source_config: dict,
        watermark_column: str | None,
        watermark_value: str | None,
        batch_size: int,
    ) -> Iterator[list[dict]]:
        """Yield batches of rows as list[dict] keyed by source column name."""
        ...


class SourceRegistry:
    def __init__(self) -> None:
        self._classes: dict[str, type] = {}

    def register(self, source_type: str, cls: type) -> None:
        self._classes[source_type] = cls

    def create(self, source_type: str, config) -> Source:
        cls = self._classes.get(source_type)
        if cls is None:
            raise ValueError(f"Unknown source type: {source_type!r}. Registered: {sorted(self._classes)}")
        return cls(config)

    def known_types(self) -> Iterable[str]:
        return sorted(self._classes)


REGISTRY = SourceRegistry()
