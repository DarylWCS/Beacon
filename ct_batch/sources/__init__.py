from sources.base import Source, SourceRegistry, REGISTRY
from sources.db2 import DB2Source

REGISTRY.register("db2", DB2Source)

__all__ = ["Source", "SourceRegistry", "REGISTRY", "DB2Source"]
