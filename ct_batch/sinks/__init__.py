from sinks.base import Sink, REGISTRY
from sinks.postgres import PostgresSink
from sinks.snowflake import SnowflakeSink
from sinks.clickhouse import ClickHouseSink

REGISTRY.register("postgres", PostgresSink)
REGISTRY.register("snowflake", SnowflakeSink)
REGISTRY.register("clickhouse", ClickHouseSink)

__all__ = ["Sink", "REGISTRY", "PostgresSink", "SnowflakeSink", "ClickHouseSink"]
