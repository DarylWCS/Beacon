from sources.base import Source, SourceRegistry, REGISTRY
from sources.csv_source import CSVSource
from sources.db2 import DB2Source

REGISTRY.register("db2", DB2Source)
REGISTRY.register("csv", CSVSource)

__all__ = ["Source", "SourceRegistry", "REGISTRY", "DB2Source", "CSVSource"]
