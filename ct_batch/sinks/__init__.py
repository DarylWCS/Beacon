from sinks.base import Sink, REGISTRY
from sinks.postgres import PostgresSink
from sinks.snowflake import SnowflakeSink

REGISTRY.register("postgres", PostgresSink)
REGISTRY.register("snowflake", SnowflakeSink)

__all__ = ["Sink", "REGISTRY", "PostgresSink", "SnowflakeSink"]
