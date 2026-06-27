"""Tests for CSV/XLSX readers — values come back as str or None."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import pandas as pd
from readers import read_rows


def test_read_csv(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("TASK_ID,EMPLOYEE_CODE,QTY\n1,DJF,5\n2,,\n", encoding="utf-8")
    rows = read_rows(str(p))
    assert rows == [
        {"TASK_ID": "1", "EMPLOYEE_CODE": "DJF", "QTY": "5"},
        {"TASK_ID": "2", "EMPLOYEE_CODE": None, "QTY": None},
    ]


def test_read_xlsx(tmp_path):
    p = tmp_path / "t.xlsx"
    pd.DataFrame({"TASK_ID": [1, 2], "EMPLOYEE_CODE": ["DJF", None]}).to_excel(p, index=False)
    rows = read_rows(str(p))
    assert rows[0]["TASK_ID"] == "1"
    assert rows[0]["EMPLOYEE_CODE"] == "DJF"
    assert rows[1]["EMPLOYEE_CODE"] is None
    assert rows[1]["TASK_ID"] == "2"


def test_unsupported_extension_raises(tmp_path):
    p = tmp_path / "t.parquet"
    p.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        read_rows(str(p))
