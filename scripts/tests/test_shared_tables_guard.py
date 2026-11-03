"""The guard on scripts that rebuild or rewrite replica tables per feed: a table more than
one feed writes (the ship feeds over the plan tables) cannot be restored by reseeding."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rebuild_replica_tables import refuse_shared, shared_tables, tables_of  # noqa: E402

PLAN = {"name": "csnx-scwt_plan_ship_hdr", "target_schema": "ct_master", "target_table": "scwt_plan_ship_hdr"}
SHIP = {"name": "csnx-scwt_ship_hdr", "target_schema": "ct_master", "target_table": "scwt_plan_ship_hdr"}
TASK = {"name": "scwt_task_replica", "target_schema": "ct_master", "target_table": "scwt_task"}


def test_shared_tables_lists_only_tables_with_several_feeds():
    assert shared_tables([PLAN, SHIP, TASK]) == {
        ("ct_master", "scwt_plan_ship_hdr"): ["csnx-scwt_plan_ship_hdr", "csnx-scwt_ship_hdr"]}


def test_refuses_without_shared_ok(capsys):
    assert refuse_shared([PLAN, SHIP, TASK], False, "drop") is True
    out = capsys.readouterr().out
    assert "csnx-scwt_ship_hdr" in out and "--shared-ok" in out


def test_goes_ahead_with_shared_ok_or_no_sharing():
    assert refuse_shared([PLAN, SHIP], True, "drop") is False
    assert refuse_shared([PLAN, TASK], False, "drop") is False


def test_a_shared_table_is_listed_once_for_dropping():
    objs = list(dict.fromkeys(t for f in (PLAN, SHIP) for t in tables_of(f)))
    assert objs == [("ct_master", "vh_scwt_plan_ship_hdr"), ("ct_master", "v_scwt_plan_ship_hdr"),
                    ("ct_master", "scwt_plan_ship_hdr_current"), ("ct_master", "scwt_plan_ship_hdr_raw")]
