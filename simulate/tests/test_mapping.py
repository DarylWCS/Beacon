"""Tests for the YAML mapping loader."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from mapping import load_mapping, SimMapping, TableMapping


def _write(tmp_path, text):
    p = tmp_path / "mapping.yaml"
    p.write_text(text, encoding="utf-8")
    return str(p)


VALID = """
tables:
  - name: scwt_task
    file: SCWT_TASK.csv
    event_type: task_completed
    source: csnx.scwt_task
    timestamp_column: COMPLETE_DATE
    event_id_keys: [TASK_ID]
    row_filter: "STATUS == 'C'"
    fields:
      task_id: TASK_ID
      employee_code: EMPLOYEE_CODE
      complete_date: COMPLETE_DATE
"""


def test_load_valid_mapping(tmp_path):
    m = load_mapping(_write(tmp_path, VALID))
    assert isinstance(m, SimMapping)
    assert len(m.tables) == 1
    t = m.tables[0]
    assert isinstance(t, TableMapping)
    assert t.name == "scwt_task"
    assert t.file == "SCWT_TASK.csv"
    assert t.event_type == "task_completed"
    assert t.source == "csnx.scwt_task"
    assert t.timestamp_column == "COMPLETE_DATE"
    assert t.event_id_keys == ["TASK_ID"]
    assert t.row_filter == "STATUS == 'C'"
    assert t.fields == {"task_id": "TASK_ID", "employee_code": "EMPLOYEE_CODE", "complete_date": "COMPLETE_DATE"}


def test_row_filter_defaults_to_none(tmp_path):
    text = VALID.replace('    row_filter: "STATUS == \'C\'"\n', "")
    m = load_mapping(_write(tmp_path, text))
    assert m.tables[0].row_filter is None


def test_missing_tables_key_raises(tmp_path):
    with pytest.raises(ValueError, match="tables"):
        load_mapping(_write(tmp_path, "other: 1\n"))


def test_missing_required_field_raises(tmp_path):
    text = VALID.replace("    event_type: task_completed\n", "")
    with pytest.raises(ValueError, match="event_type"):
        load_mapping(_write(tmp_path, text))


def test_empty_event_id_keys_raises(tmp_path):
    text = VALID.replace("    event_id_keys: [TASK_ID]\n", "    event_id_keys: []\n")
    with pytest.raises(ValueError, match="event_id_keys"):
        load_mapping(_write(tmp_path, text))
