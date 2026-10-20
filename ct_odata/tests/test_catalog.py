import pytest

from catalog import ReportingCatalog, build_model, map_type
from config import Config
from settings import Settings
from tests.fakes import FakeCh, FakeRegistry, client_row


@pytest.mark.parametrize("ch_type,group,edm,nullable,precision,scale", [
    ("String", "dimension", "Edm.String", False, None, None),
    ("FixedString(3)", "dimension", "Edm.String", False, None, None),
    ("Enum8('a' = 1)", "dimension", "Edm.String", False, None, None),
    ("LowCardinality(String)", "fact", "Edm.String", False, None, None),
    ("LowCardinality(Nullable(String))", "fact", "Edm.String", True, None, None),
    ("Int8", "detail", "Edm.Int32", False, None, None),
    ("UInt16", "detail", "Edm.Int32", False, None, None),
    ("Int32", "detail", "Edm.Int32", False, None, None),
    ("UInt32", "detail", "Edm.Int64", False, None, None),
    ("Int64", "detail", "Edm.Int64", False, None, None),
    ("UInt64", "measures", "Edm.Int64", False, None, None),
    ("UInt64", "detail", "Edm.Decimal", False, 20, 0),
    ("UInt64", "dimension", "Edm.Decimal", False, 20, 0),
    ("Int128", "detail", "Edm.String", False, None, None),
    ("UInt256", "detail", "Edm.String", False, None, None),
    ("Float32", "detail", "Edm.Double", False, None, None),
    ("Nullable(Float64)", "detail", "Edm.Double", True, None, None),
    ("Decimal(15, 5)", "detail", "Edm.Decimal", False, 15, 5),
    ("Nullable(Decimal(9, 3))", "detail", "Edm.Decimal", True, 9, 3),
    ("Decimal64(4)", "detail", "Edm.Decimal", False, 18, 4),
    ("Bool", "detail", "Edm.Boolean", False, None, None),
    ("Date", "detail", "Edm.Date", False, None, None),
    ("Date32", "detail", "Edm.Date", False, None, None),
    ("DateTime", "measures", "Edm.DateTimeOffset", False, 0, None),
    ("DateTime('UTC')", "detail", "Edm.DateTimeOffset", False, 0, None),
    ("DateTime64(3, 'UTC')", "detail", "Edm.DateTimeOffset", False, 3, None),
    ("Nullable(DateTime)", "detail", "Edm.DateTimeOffset", True, 0, None),
    ("UUID", "detail", "Edm.Guid", False, None, None),
])
def test_type_map(ch_type, group, edm, nullable, precision, scale):
    p = map_type("c", ch_type, group)
    assert (p.edm, p.nullable, p.precision, p.scale) == (edm, nullable, precision, scale)


@pytest.mark.parametrize("ch_type", ["Array(String)", "Map(String, UInt8)", "Tuple(a UInt8)",
                                     "IPv4", "IPv6", "JSON", "Nested(a UInt8)"])
def test_not_exposed(ch_type):
    assert map_type("c", ch_type, "detail") is None


# A small ct_reporting: one measure, the support views, a dimension, a fact, a detail view,
# and the cases that must be skipped.
COLUMNS = [
    ("kv_picks", "tenant_id", "UInt16"), ("kv_picks", "company_code", "String"),
    ("kv_picks", "bucket", "DateTime"), ("kv_picks", "bucket_date", "Date"),
    ("kv_picks", "section_code", "String"), ("kv_picks", "total", "Float64"),
    ("kv_picks", "n", "Int64"),
    ("kv_orphan", "tenant_id", "UInt16"),
    ("kv__catalog", "measure_id", "String"), ("kv__catalog", "display_name", "String"),
    ("kv__thresholds", "metric_id", "String"), ("kv__thresholds", "tenant_id", "UInt16"),
    ("kv__thresholds", "company_code", "String"), ("kv__thresholds", "warehouse_key", "String"),
    ("kv__thresholds", "effective_from", "Date"), ("kv__thresholds", "red_value", "Nullable(Float64)"),
    ("dv_item", "tenant_id", "UInt16"), ("dv_item", "item_code", "String"),
    ("dv_item", "tags", "Array(String)"),
    ("dv_task", "tenant_id", "UInt16"), ("dv_task", "task_id", "Int32"),
    ("dv_task", "created_date", "Date"),
    ("dv_nullkey", "tenant_id", "UInt16"), ("dv_nullkey", "code", "Nullable(String)"),
    ("dv_hidden", "tenant_id", "UInt16"),
    ("rv_scwt_task", "tenant_id", "UInt16"), ("rv_scwt_task", "cpy_cd", "String"),
    ("rv_scwt_task", "task_id", "Int32"), ("rv_scwt_task", "create_date", "Date"),
    ("rv_scwt_task", "qty", "UInt64"),
    ("rv_scwt_door", "tenant_id", "UInt16"), ("rv_scwt_door", "door", "String"),
    ("dv_nowindow", "tenant_id", "UInt16"), ("dv_nowindow", "id", "Int32"),
    ("rv_bad_window", "tenant_id", "UInt16"), ("rv_bad_window", "id", "Int32"),
    ("rv_bad_window", "note", "String"),
]
VIEWS = {
    "dv_item": {"view": "dv_item", "kind": "dimension", "date_column": None,
                "key_columns": ["tenant_id", "item_code"], "enabled": True},
    "dv_task": {"view": "dv_task", "kind": "fact", "date_column": "created_date",
                "key_columns": ["tenant_id", "task_id"], "enabled": True},
    "dv_nullkey": {"view": "dv_nullkey", "kind": "dimension", "date_column": None,
                   "key_columns": ["tenant_id", "code"], "enabled": True},
    "rv_scwt_task": {"view": "rv_scwt_task", "kind": "detail", "date_column": "create_date",
                     "key_columns": None, "enabled": True},
    "rv_bad_window": {"view": "rv_bad_window", "kind": "detail", "date_column": "note",
                      "key_columns": ["tenant_id", "id"], "enabled": True},
    "rv_scwt_door": {"view": "rv_scwt_door", "kind": "detail", "date_column": None,
                     "key_columns": None, "enabled": True},
    "dv_nowindow": {"view": "dv_nowindow", "kind": "fact", "date_column": None,
                    "key_columns": ["tenant_id", "id"], "enabled": True},
    "rv_gone": {"view": "rv_gone", "kind": "detail", "date_column": "d",
                "key_columns": ["id"], "enabled": True},
}
MEASURES = {"kv_picks": {"id": "picks", "view": "kv_picks", "display_name": "Picks",
                         "key_columns": ["tenant_id", "company_code", "bucket", "section_code"]}}
TEXT = {"picks": ("Picks", "Shipper cases picked")}
SORTING = {"scwt_task_current": "tenant_id, cpy_cd, task_id", "scwt_door_current": "tenant_id, door"}


def model():
    return build_model("ct_reporting", COLUMNS, TEXT, SORTING, VIEWS, MEASURES)


def test_sets_and_groups():
    m = model()
    assert {n: s.group for n, s in m.sets.items()} == {
        "kv_picks": "measures", "kv__catalog": "measures", "kv__thresholds": "measures",
        "dv_item": "dimension", "dv_task": "fact", "rv_scwt_task": "detail", "rv_scwt_door": "detail"}
    assert "dv_hidden" not in m.sets                          # no odata_views row: not exposed


def test_keys():
    m = model()
    assert m.sets["kv_picks"].key == ["tenant_id", "company_code", "bucket", "section_code"]
    assert m.sets["kv__thresholds"].key == ["metric_id", "tenant_id", "company_code",
                                            "warehouse_key", "effective_from"]
    assert m.sets["kv__catalog"].key == ["measure_id"]
    assert m.sets["dv_item"].key == ["tenant_id", "item_code"]
    assert m.sets["rv_scwt_task"].key == ["tenant_id", "cpy_cd", "task_id"]   # from the sorting key


def test_skipped_with_reasons():
    reasons = {s["set"]: s["reason"] for s in model().skipped}
    assert "no measure" in reasons["kv_orphan"]
    assert "nullable" in reasons["dv_nullkey"]
    assert "not a date" in reasons["rv_bad_window"]
    assert "not found in ClickHouse" in reasons["rv_gone"]
    assert "fact view needs a window column" in reasons["dv_nowindow"]


def test_detail_without_date_column_is_read_whole():
    m = model()
    door, task = m.sets["rv_scwt_door"], m.sets["rv_scwt_task"]
    assert not door.windowed and door.key == ["tenant_id", "door"]
    assert door.description == "Detail view; read whole."
    assert task.windowed and m.sets["dv_task"].windowed


def test_dropped_column_and_types():
    m = model()
    assert m.sets["dv_item"].dropped == ["tags Array(String)"]
    assert m.sets["dv_item"].prop("tags") is None
    assert m.sets["rv_scwt_task"].prop("qty").edm == "Edm.Decimal"
    assert m.sets["kv__thresholds"].prop("red_value").nullable


def test_descriptions():
    m = model()
    assert m.sets["kv_picks"].description.startswith("Picks — Shipper cases picked")
    assert "wall-clock" in m.sets["kv_picks"].description
    assert "created_date" in m.sets["dv_task"].description


def test_refresh_reads_clickhouse_and_keeps_last_good():
    from catalog import COLUMNS_SQL, MEASURE_TEXT_SQL, SORTING_KEYS_SQL
    ch = FakeCh({COLUMNS_SQL: (["table", "name", "type"], COLUMNS),
                 MEASURE_TEXT_SQL: (["measure_id", "display_name", "definition"],
                                    [("picks", "Picks", "Shipper cases picked")]),
                 SORTING_KEYS_SQL: (["name", "sorting_key"], list(SORTING.items()))})
    s = Settings(Config())
    s.load({"tenant_id": 1, "views": list(VIEWS.values()), "measures": list(MEASURES.values())})
    cat = ReportingCatalog(Config(), ch, s, FakeRegistry(client_row()))
    cat.refresh()
    assert len(cat.model("ct_reporting").sets) == 7
    assert ch.queries[0][1] == {"db": "ct_reporting"}
    ch.answers = {}                                   # ClickHouse now fails every query
    cat.refresh()
    assert len(cat.model("ct_reporting").sets) == 7 and cat.health()["catalog_error"]


def test_no_refresh_before_settings_or_connection():
    ch = FakeCh()
    cat = ReportingCatalog(Config(), ch, Settings(Config()))
    cat.refresh()
    assert ch.queries == [] and cat.model("ct_reporting") is None
