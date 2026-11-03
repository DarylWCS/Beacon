"""Migration files keep a change title as one YAML string, whatever punctuation it has.
3 Nov 2026: the title "dv_received_pallet: one row per pallet received (M-031)" was
written as `name: dv_received_pallet: one row ...`, which is not valid YAML, and
Houseplant failed on it at apply time."""
import pytest
import yaml

from app.schema import migration_file


def _sections():
    return migration_file.Sections(up={"development": "SELECT 1;"}, down={"development": "SELECT 1;"})


@pytest.mark.parametrize("title", [
    "dv_received_pallet: one row per pallet received (M-031)",
    "drop # the old tables",
    "- leading dash",
    'quote " and back\\slash',
    "Ünïcode – dash",
    "plain title",
])
def test_title_with_yaml_punctuation_round_trips(title):
    text = migration_file.render("20261103180000", title, "ct_reporting.dv_x", _sections())
    doc = yaml.safe_load(text)
    assert doc["name"] == title and doc["table"] == "ct_reporting.dv_x"
    assert migration_file.validate_text(text) == []


def test_write_keeps_the_title_and_reads_back(tmp_path):
    root = str(tmp_path / "clickhouse")
    title = "dv_received_pallet: one row per pallet received (M-031)"
    migration_file.write("20261103180000", title, "ct_reporting.dv_received_pallet", _sections(), root)
    assert migration_file.list_files(root) == {
        "20261103180000": "20261103180000_dv_received_pallet_one_row_per_pallet_received_m_031.yml"}
    doc = yaml.safe_load(migration_file.read("20261103180000", root))
    assert doc["name"] == title and doc["table"] == "ct_reporting.dv_received_pallet"
