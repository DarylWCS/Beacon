"""Column classification for CD tables (no DB2 needed)."""

import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# cd_registry imports ibm_db at module level; stub it so the pure helper is importable on the host.
sys.modules.setdefault("ibm_db", types.ModuleType("ibm_db"))

from cd_registry import split_columns  # noqa: E402


def test_system_columns_excluded_and_before_images_paired():
    cols = ["IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION",
            "TASK_ID", "STATUS", "XTASK_ID", "XSTATUS"]
    data, before = split_columns(cols)
    assert data == ["TASK_ID", "STATUS"]
    assert before == ["XTASK_ID", "XSTATUS"]


def test_data_column_starting_with_x_is_not_a_before_image():
    # XREF_CODE has no REF_CODE twin, so it is ordinary data
    data, before = split_columns(["IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION", "XREF_CODE", "ID"])
    assert data == ["XREF_CODE", "ID"]
    assert before == []


def test_image_after_only_registration_has_no_before_columns():
    data, before = split_columns(["IBMSNAP_COMMITSEQ", "IBMSNAP_INTENTSEQ", "IBMSNAP_OPERATION", "A", "B"])
    assert data == ["A", "B"]
    assert before == []
