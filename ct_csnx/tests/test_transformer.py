"""Tests for the CDC event transformer."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from transformer import transform_event, transform_debezium_message, _apply_transform, _evaluate_computed_field
from mapping_loader import CDCMapping, FieldMapping, ComputedField, EventLookup, LookupJoinColumn, LookupFieldMapping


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


class TestChangeColumnFilter:
    def _make_mapping_with_change_cols(self, change_columns: list[str]) -> CDCMapping:
        m = _make_mapping()
        m.change_columns = change_columns
        return m

    def test_update_emits_when_watched_column_changed(self):
        mapping = self._make_mapping_with_change_cols(["ON_TIME_FLG"])
        event = _make_debezium_event(
            op="u",
            before={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "N"},
        )
        result = transform_event(event, mapping)
        assert result is not None
        assert result["on_time"] is False

    def test_update_skipped_when_watched_column_unchanged(self):
        mapping = self._make_mapping_with_change_cols(["ON_TIME_FLG"])
        event = _make_debezium_event(
            op="u",
            before={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "NA", "SHIP_COST": "50", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is None  # skipped because ON_TIME_FLG didn't change

    def test_update_emits_when_any_watched_column_changed(self):
        mapping = self._make_mapping_with_change_cols(["SHIP_COST", "ON_TIME_FLG"])
        event = _make_debezium_event(
            op="u",
            before={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "50", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None  # SHIP_COST changed

    def test_insert_not_affected_by_change_columns(self):
        mapping = self._make_mapping_with_change_cols(["ON_TIME_FLG"])
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None  # INSERT always emits

    def test_delete_not_affected_by_change_columns(self):
        mapping = self._make_mapping_with_change_cols(["ON_TIME_FLG"])
        event = _make_debezium_event(
            op="d",
            before={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None  # DELETE always emits

    def test_empty_change_columns_emits_on_any_update(self):
        mapping = self._make_mapping_with_change_cols([])
        event = _make_debezium_event(
            op="u",
            before={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "NA", "SHIP_COST": "45", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None  # no filter, any change emits


class TestComputedFields:
    def test_concatenation(self):
        mapping = _make_mapping()
        mapping.computed_fields = [
            ComputedField(target_field="route", expression="ORIGIN_LOC + ' -> ' + DEST_LOC"),
        ]
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y",
                   "ORIGIN_LOC": "Sydney", "DEST_LOC": "London"},
        )
        result = transform_event(event, mapping)
        assert result is not None
        assert result["route"] == "Sydney -> London"

    def test_numeric_expression(self):
        mapping = _make_mapping()
        mapping.computed_fields = [
            ComputedField(target_field="cost_with_tax", expression="float(SHIP_COST) * 1.1"),
        ]
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "100", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None
        assert abs(result["cost_with_tax"] - 110.0) < 0.01

    def test_bad_expression_returns_none(self):
        mapping = _make_mapping()
        mapping.computed_fields = [
            ComputedField(target_field="bad", expression="NONEXISTENT_COL + ' test'"),
        ]
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None
        assert result["bad"] is None  # failed expression returns None

    def test_empty_computed_fields(self):
        mapping = _make_mapping()
        mapping.computed_fields = []
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None
        assert "route" not in result  # no computed fields added

    def test_evaluate_computed_field_directly(self):
        row = {"FIRST": "John", "LAST": "Doe"}
        cf = ComputedField(target_field="full_name", expression="FIRST + ' ' + LAST")
        assert _evaluate_computed_field(row, cf) == "John Doe"


class MockLookupExecutor:
    """Mock lookup executor for testing."""

    def __init__(self, data: dict[str, dict]):
        """data: { 'SCHEMA.TABLE': { (key_vals...): {col: val, ...} } }"""
        self._data = data

    def execute_lookup(self, lookup: EventLookup, row: dict) -> dict | None:
        table_key = f"{lookup.lookup_schema}.{lookup.lookup_table}"
        table_data = self._data.get(table_key, {})
        key_vals = tuple(row.get(jc.source_column) for jc in lookup.join_columns)
        return table_data.get(key_vals)


class TestEventLookups:
    def _make_mapping_with_lookup(self) -> CDCMapping:
        m = _make_mapping()
        m.lookups = [
            EventLookup(
                lookup_schema="CSNX",
                lookup_table="SHIPMENT_HEADER",
                join_columns=[
                    LookupJoinColumn(source_column="HEADER_ID", lookup_column="HEADER_ID"),
                ],
                field_mappings=[
                    LookupFieldMapping(lookup_column="CARRIER_NAME", target_field="carrier_name"),
                    LookupFieldMapping(lookup_column="CUSTOMER_CODE", target_field="customer"),
                ],
            ),
        ]
        return m

    def test_lookup_enriches_event(self):
        mapping = self._make_mapping_with_lookup()
        executor = MockLookupExecutor({
            "CSNX.SHIPMENT_HEADER": {
                ("H001",): {"CARRIER_NAME": "FedEx Express", "CUSTOMER_CODE": "CUST-42"},
            },
        })
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "HEADER_ID": "H001"},
        )
        result = transform_event(event, mapping, lookup_executor=executor)
        assert result is not None
        assert result["carrier_name"] == "FedEx Express"
        assert result["customer"] == "CUST-42"

    def test_lookup_not_found_skips_fields(self):
        mapping = self._make_mapping_with_lookup()
        executor = MockLookupExecutor({"CSNX.SHIPMENT_HEADER": {}})
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "HEADER_ID": "MISSING"},
        )
        result = transform_event(event, mapping, lookup_executor=executor)
        assert result is not None
        assert "carrier_name" not in result
        assert "customer" not in result

    def test_no_executor_skips_lookups(self):
        mapping = self._make_mapping_with_lookup()
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "HEADER_ID": "H001"},
        )
        result = transform_event(event, mapping, lookup_executor=None)
        assert result is not None
        assert "carrier_name" not in result  # no executor, no lookups

    def test_multi_column_join(self):
        mapping = _make_mapping()
        mapping.lookups = [
            EventLookup(
                lookup_schema="CSNX",
                lookup_table="ORDER_DETAIL",
                join_columns=[
                    LookupJoinColumn(source_column="ORDER_ID", lookup_column="ORDER_ID"),
                    LookupJoinColumn(source_column="LINE_NUM", lookup_column="LINE_NUM"),
                ],
                field_mappings=[
                    LookupFieldMapping(lookup_column="PRODUCT_NAME", target_field="product"),
                ],
            ),
        ]
        executor = MockLookupExecutor({
            "CSNX.ORDER_DETAIL": {
                ("ORD-1", "10"): {"PRODUCT_NAME": "Widget A"},
            },
        })
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y",
                   "ORDER_ID": "ORD-1", "LINE_NUM": "10"},
        )
        result = transform_event(event, mapping, lookup_executor=executor)
        assert result is not None
        assert result["product"] == "Widget A"

    def test_lookup_with_transform(self):
        mapping = _make_mapping()
        mapping.lookups = [
            EventLookup(
                lookup_schema="CSNX",
                lookup_table="HEADER",
                join_columns=[LookupJoinColumn(source_column="HDR_ID", lookup_column="ID")],
                field_mappings=[
                    LookupFieldMapping(lookup_column="PRIORITY", target_field="priority", transform="value.lower()"),
                ],
            ),
        ]
        executor = MockLookupExecutor({
            "CSNX.HEADER": {
                ("H1",): {"PRIORITY": "HIGH"},
            },
        })
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "HDR_ID": "H1"},
        )
        result = transform_event(event, mapping, lookup_executor=executor)
        assert result is not None
        assert result["priority"] == "high"


class TestRowFilter:
    def test_matching_filter_emits(self):
        mapping = _make_mapping()
        mapping.row_filter = "STATUS == 'COMPLETED'"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "STATUS": "COMPLETED"},
        )
        result = transform_event(event, mapping)
        assert result is not None

    def test_non_matching_filter_skips(self):
        mapping = _make_mapping()
        mapping.row_filter = "STATUS == 'COMPLETED'"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "STATUS": "PENDING"},
        )
        result = transform_event(event, mapping)
        assert result is None

    def test_in_operator(self):
        mapping = _make_mapping()
        mapping.row_filter = "REGION in ('EU', 'NA')"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "REGION": "EU"},
        )
        result = transform_event(event, mapping)
        assert result is not None

    def test_in_operator_excludes(self):
        mapping = _make_mapping()
        mapping.row_filter = "REGION in ('EU', 'NA')"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y", "REGION": "APAC"},
        )
        result = transform_event(event, mapping)
        assert result is None

    def test_numeric_filter(self):
        mapping = _make_mapping()
        mapping.row_filter = "float(SHIP_COST) > 100"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "150", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None

    def test_numeric_filter_excludes(self):
        mapping = _make_mapping()
        mapping.row_filter = "float(SHIP_COST) > 100"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "50", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is None

    def test_empty_filter_emits(self):
        mapping = _make_mapping()
        mapping.row_filter = ""
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is not None

    def test_bad_filter_skips(self):
        mapping = _make_mapping()
        mapping.row_filter = "NONEXISTENT > 5"
        event = _make_debezium_event(
            op="c",
            after={"CARRIER_CODE": "FedEx", "DEST_REGION": "EU", "SHIP_COST": "10", "ON_TIME_FLG": "Y"},
        )
        result = transform_event(event, mapping)
        assert result is None  # bad filter = skip for safety


class TestTenantAndCompany:
    def test_stamps_tenant_and_row_company(self):
        event = _make_debezium_event(op="c", after={"CARRIER_CODE": "DHL", "CPY_CD": "01  "})
        result = transform_event(event, _make_mapping(), tenant_id=7)
        assert result["tenant_id"] == 7
        assert result["company_code"] == "01"
        assert "tenant_id" not in result["data"] and "company_code" not in result["data"]

    def test_mapped_company_code_wins(self):
        mapping = _make_mapping()
        mapping.field_mappings.append(FieldMapping(source_column="OWNER_CPY", target_field="company_code"))
        event = _make_debezium_event(op="c", after={"CPY_CD": "01", "OWNER_CPY": "02"})
        assert transform_event(event, mapping)["company_code"] == "02"

    def test_no_company_is_blank_and_tenant_defaults(self):
        event = _make_debezium_event(op="c", after={"CARRIER_CODE": "DHL"})
        result = transform_event(event, _make_mapping())
        assert result["company_code"] == "" and result["tenant_id"] == 1

    def test_delete_takes_company_from_before(self):
        event = _make_debezium_event(op="d", before={"CPY_CD": "03"})
        assert transform_event(event, _make_mapping(), tenant_id=2)["company_code"] == "03"

    def test_message_passes_tenant_to_every_mapping(self):
        event = _make_debezium_event(op="c", after={"CPY_CD": "01"})
        results = transform_debezium_message(event, [_make_mapping(), _make_mapping()], tenant_id=4)
        assert [r["tenant_id"] for r in results] == [4, 4]
