"""DB2 catalog type rendering for the UI's introspect button."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# sources/db2.py imports the IBM driver at module level; stub it so the pure helper is importable.
for mod in ("ibm_db", "ibm_db_dbi"):
    sys.modules.setdefault(mod, types.ModuleType(mod))

from sources.db2 import format_db2_type  # noqa: E402


def test_decimal_carries_precision_and_scale():
    assert format_db2_type("DECIMAL", 15, 5) == "DECIMAL(15,5)"
    assert format_db2_type("NUMERIC", 11, 6) == "NUMERIC(11,6)"


def test_decimal_zero_scale():
    assert format_db2_type("DECIMAL", 9, 0) == "DECIMAL(9,0)"
    assert format_db2_type("DECIMAL", 9, None) == "DECIMAL(9,0)"


def test_other_types_are_bare_and_uppercased():
    assert format_db2_type("VARCHAR", 30, 0) == "VARCHAR"
    assert format_db2_type("integer", 4, 0) == "INTEGER"
    assert format_db2_type("TIMESTAMP", 10, 6) == "TIMESTAMP"
    assert format_db2_type("  DATE ", 4, 0) == "DATE"
