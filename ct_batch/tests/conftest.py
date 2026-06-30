"""Test bootstrap for ct_batch.

The production deps `ibm_db` / `ibm_db_dbi` (DB2 driver) and `clickhouse_connect`
are not installed in local/CI dev environments. Importing `runner` or the DB2
source pulls them in transitively, so stub them as empty modules before any test
imports run. Tests that exercise ClickHouse behavior install their own fake
`get_client` on top of this stub.
"""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

for _name in ("ibm_db", "ibm_db_dbi", "clickhouse_connect"):
    if _name not in sys.modules:
        sys.modules[_name] = types.ModuleType(_name)
