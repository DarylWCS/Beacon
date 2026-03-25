"""Seed the database with initial data matching ct_config mock data."""
import asyncio
from app.db import async_session, engine
from app.models import Base, EventType, EventField, Accumulator, Metric, Tag, CDCMapping, FieldMapping


async def seed():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as db:
        # Check if already seeded
        from sqlalchemy import select, func
        count = (await db.execute(select(func.count()).select_from(Tag))).scalar()
        if count and count > 0:
            print("Database already seeded, skipping.")
            return

        # Tags
        tags = [
            Tag(id="tag-1", name="Performance", color="blue", description="Delivery performance metrics"),
            Tag(id="tag-2", name="Cost", color="green", description="Cost-related KPIs"),
            Tag(id="tag-3", name="SLA", color="red", description="Service level agreement tracking"),
            Tag(id="tag-4", name="Carrier", color="purple", description="Carrier-specific metrics"),
        ]
        db.add_all(tags)

        # Event Types
        evt1 = EventType(id="evt-1", name="delivery", description="Delivery completion events from carriers")
        evt1.fields = [
            EventField(name="event_type", type="string"),
            EventField(name="carrier", type="string"),
            EventField(name="region", type="string"),
            EventField(name="cost", type="number"),
            EventField(name="on_time", type="boolean"),
            EventField(name="weight", type="number"),
            EventField(name="timestamp", type="date"),
        ]
        evt2 = EventType(id="evt-2", name="shipment", description="Shipment dispatch events")
        evt2.fields = [
            EventField(name="event_type", type="string"),
            EventField(name="origin", type="string"),
            EventField(name="destination", type="string"),
            EventField(name="carrier", type="string"),
            EventField(name="ship_date", type="date"),
            EventField(name="cost", type="number"),
        ]
        evt3 = EventType(id="evt-3", name="exception", description="Delivery exception and damage reports")
        evt3.fields = [
            EventField(name="event_type", type="string"),
            EventField(name="carrier", type="string"),
            EventField(name="region", type="string"),
            EventField(name="exception_type", type="string"),
            EventField(name="severity", type="string"),
            EventField(name="timestamp", type="date"),
        ]
        db.add_all([evt1, evt2, evt3])

        # Accumulators
        accumulators = [
            Accumulator(id="total_deliveries", display_name="Total Deliveries", type="COUNT", filter="event_type == 'delivery'", group_by=["carrier", "region"]),
            Accumulator(id="late_count", display_name="Late Deliveries", type="COUNT", filter="event_type == 'delivery' AND on_time == false", group_by=["carrier", "region"]),
            Accumulator(id="total_cost", display_name="Total Cost", type="SUM", source_field="cost", filter="event_type == 'delivery'", group_by=["carrier"]),
            Accumulator(id="max_delivery_cost", display_name="Max Delivery Cost", type="MAX", source_field="cost", filter="event_type == 'delivery'", group_by=["carrier"]),
            Accumulator(id="avg_weight", display_name="Average Weight", type="AVG", source_field="weight", filter="event_type == 'delivery'", group_by=["carrier", "region"]),
            Accumulator(id="exception_count", display_name="Exception Count", type="COUNT", filter="event_type == 'exception'", group_by=["carrier", "region"]),
        ]
        db.add_all(accumulators)

        # Metrics
        metrics = [
            Metric(
                id="late_pct", display_name="Late Delivery %",
                description="Percentage of deliveries that arrived late",
                formula="IF(total_deliveries > 0, (late_count / total_deliveries) * 100, 0)",
                unit="%",
                thresholds={"red": "> 15", "amber": "> 5", "green": "<= 5"},
                tags=["tag-1", "tag-3"],
                benchmarks=[
                    {"name": "Industry Average", "value": 8, "description": "Industry benchmark for late deliveries"},
                    {"name": "SLA Target", "value": 5, "description": "Contractual SLA target"},
                ],
            ),
            Metric(
                id="cost_per_delivery", display_name="Cost per Delivery",
                description="Average cost per delivery",
                formula="IF(total_deliveries > 0, total_cost / total_deliveries, 0)",
                unit="$", thresholds=None, tags=["tag-2"],
                benchmarks=[{"name": "Budget Target", "value": 35, "description": "Target cost per delivery"}],
            ),
            Metric(
                id="health_score", display_name="Health Score",
                description="Overall delivery health score (0-100)",
                formula="CLAMP(100 - late_pct, 0, 100)",
                unit="score",
                thresholds={"red": "< 85", "amber": "< 95", "green": ">= 95"},
                tags=["tag-1"], benchmarks=[],
            ),
            Metric(
                id="exception_rate", display_name="Exception Rate",
                description="Rate of exceptions per delivery",
                formula="IF(total_deliveries > 0, (exception_count / total_deliveries) * 100, 0)",
                unit="%",
                thresholds={"red": "> 10", "amber": "> 3", "green": "<= 3"},
                tags=["tag-1", "tag-4"], benchmarks=[],
            ),
        ]
        db.add_all(metrics)

        # CDC Mappings
        cdc1 = CDCMapping(
            id="cdc-1", name="Shipment Header to Delivery",
            source_table="SHIPMENT_HEADER", source_schema="CSNX",
            operations=["INSERT", "UPDATE"], event_type="delivery",
            active=True, description="Maps shipment header changes to delivery events.",
        )
        cdc1.field_mappings = [
            FieldMapping(source_column="CARRIER_CODE", target_field="carrier"),
            FieldMapping(source_column="DEST_REGION", target_field="region"),
            FieldMapping(source_column="SHIP_COST", target_field="cost", transform="float(value)"),
            FieldMapping(source_column="ON_TIME_FLG", target_field="on_time", transform="value == 'Y'"),
            FieldMapping(source_column="WEIGHT_KG", target_field="weight", transform="float(value)"),
        ]
        cdc2 = CDCMapping(
            id="cdc-2", name="Exception Log to Exception",
            source_table="EXCEPTION_LOG", source_schema="CSNX",
            operations=["INSERT"], event_type="exception",
            active=True, description="Maps exception log inserts to exception events.",
        )
        cdc2.field_mappings = [
            FieldMapping(source_column="CARRIER_CODE", target_field="carrier"),
            FieldMapping(source_column="REGION_CODE", target_field="region"),
            FieldMapping(source_column="EXCEPTION_TYPE", target_field="exception_type", transform="value.lower()"),
            FieldMapping(source_column="SEVERITY_LEVEL", target_field="severity", transform="value.lower()"),
        ]
        cdc3 = CDCMapping(
            id="cdc-3", name="Dispatch Record to Shipment",
            source_table="DISPATCH_RECORD", source_schema="CSNX",
            operations=["INSERT"], event_type="shipment",
            active=False, description="Maps dispatch records to shipment events. Currently inactive.",
        )
        cdc3.field_mappings = [
            FieldMapping(source_column="ORIGIN_LOC", target_field="origin"),
            FieldMapping(source_column="DEST_LOC", target_field="destination"),
            FieldMapping(source_column="CARRIER_CODE", target_field="carrier"),
            FieldMapping(source_column="DISPATCH_DATE", target_field="ship_date"),
            FieldMapping(source_column="TOTAL_COST", target_field="cost", transform="float(value)"),
        ]
        db.add_all([cdc1, cdc2, cdc3])

        await db.commit()
        print("Database seeded successfully.")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
