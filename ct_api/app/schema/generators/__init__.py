"""Generators: DDL for generated ClickHouse objects, from configuration (plan Phase 3).

Each module turns one kind of configuration into statements:

    replica          a cdc feed      -> <t>_raw, vh_<t>, <t>_current, v_<t>   (copied from ct_replica_writer)
    reporting_views  a cdc feed      -> ct_reporting.rv_<t>, rh_<t>           (moved from reporting step 10)
    events           an event type   -> ct_events.<slug>_raw, _current, _current_mv (copied from ct_writer)
    tenant_scope     a tenant table  -> its tenant_scope row policy
Measures (kv_, agg_, kv__*) keep their builders in app/metrics; app/schema/record.py
records what they built.

A Statement names the object it creates, so a build can record each object's hash.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.models.schema import object_id


@dataclass
class Statement:
    kind: str
    database: str
    name: str
    sql: str
    depends_on: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return object_id(self.kind, self.database, self.name)
