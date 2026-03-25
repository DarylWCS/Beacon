"""Tests for the CDC event transformer."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from transformer import transform_event, transform_debezium_message, _apply_transform
from mapping_loader import CDCMapping, FieldMapping


def _make_mapping() -> CDCMapping:
    return CDCMapping(
        id="cdc-1",
        name="Shipment Header to Delivery",
        source_table="SHIPMENT_HEADER",
        source_schema="CSNX",
        operations=["INSERT", "UPDATE"],
        event_type="delivery",
        field_mappings=[
            FieldMapping(source_column="CARRIER_CODE", target_field="carrier"),
            FieldMapping(source_column="DEST_REGION", target_field="region"),
            FieldMapping(source_column="SHIP_COST", target_field="cost", transform="float(value)"),
            FieldMapping(source_column="ON_TIME_FLG", target_field="on_time", transform="value == 'Y'"),
        ],
    )


def _make_debezium_event(op="c", after=None, before=None, ts_ms=None):
    event = {
        "op": op,
        "source": {
            "schema": "CSNX",
            "table": "SHIPMENT_HEADER",
            "ts_ms": ts_ms or 1706000000000,
        },
        "ts_ms": ts_ms or 1706000000000,
    }
    if after is not None:
        event["after"] = after
    if before is not None:
        event["before"] = before
    return event


class TestApplyTransform:
    def test_none_transform_returns_value(self):
        assert _apply_transform("hello", None) == "hello"

    def test_none_value_returns_none(self):
        assert _apply_transform(None, "float(value)") is None

    def test_float_transform(self):
        assert _apply_transform("42.5", "float(value)") == 42.5

    def test_int_transform(self):
        assert _apply_transform("42", "int(value)") == 42

    def test_boolean_equality(self):
        assert _apply_transform("Y", "value == 'Y'") is True
        assert _apply_transform("N", "value == 'Y'") is False

    def test_lower_transform(self):
        assert _apply_transform("HIGH", "value.lower()") == "high"

    def test_bad_transform_returns_original(self):
        assert _apply_transform("hello", "int(value)") == "hello"


class TestTransformEvent:
    def test_insert_event(self):
        mapping = _make_mapping()
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45.50", "ON_TIME_FLG": "Y"},
        )

        result = transform_event(event, mapping)

        assert result is not None
        assert result["event_type"] == "delivery"
        assert result["carrier"] == "FedEx"
        assert result["region"] == "EU"
        assert result["cost"] == 45.5
        assert result["on_time"] is True
        assert "event_id" in result
        assert "timestamp" in result
        assert result["source"]["operation"] == "INSERT"

    def test_update_event(self):
        mapping = _make_mapping()
        event = _make_debezium_event(
            op="u",
            after={"CARRIER_CODE": "DHL", "DEST_REGION": "NA", "SHIP_COST": "32.00", "ON_TIME_FLG": "N"},
        )

        result = transform_event(event, mapping)

        assert result is not None
        assert result["carrier"] == "DHL"
        assert result["on_time"] is False
        assert result["source"]["operation"] == "UPDATE"

    def test_delete_uses_before(self):
        mapping = _make_mapping()
        event = _make_debezium_event(
            op="d",
            before={"CARRIER_CODE": "UPS", "DEST_REGION": "APAC", "SHIP_COST": "55.00", "ON_TIME_FLG": "Y"},
        )

        result = transform_event(event, mapping)

        assert result is not None
        assert result["carrier"] == "UPS"
        assert result["source"]["operation"] == "DELETE"

    def test_unknown_op_returns_none(self):
        mapping = _make_mapping()
        event = {"op": "x", "source": {"schema": "CSNX", "table": "SHIPMENT_HEADER"}}

        result = transform_event(event, mapping)
        assert result is None

    def test_missing_row_returns_none(self):
        mapping = _make_mapping()
        event = _make_debezium_event(op="c")  # no after

        result = transform_event(event, mapping)
        assert result is None

    def test_debezium_timestamp_used(self):
        mapping = _make_mapping()
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
            ts_ms=1706000000000,
        )

        result = transform_event(event, mapping)
        assert result is not None
        assert "2024-01-23" in result["timestamp"]


class TestTransformDebeziumMessage:
    def test_returns_events_for_matching_mappings(self):
        mapping = _make_mapping()
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
        )

        results = transform_debezium_message(event, [mapping])
        assert len(results) == 1
        assert results[0]["event_type"] == "delivery"

    def test_empty_when_no_mappings(self):
        event = _make_debezium_event(op="c", after={"FOO": "bar"})
        results = transform_debezium_message(event, [])
        assert results == []
