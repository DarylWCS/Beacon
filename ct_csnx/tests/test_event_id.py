"""event_id must be a function of the CD row so a re-polled batch collapses downstream."""

import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from transformer import deterministic_event_id  # noqa: E402

CD = {"schema": "CSNX_CDC", "table": "CD_TASK", "commitseq": "00" * 9 + "2c", "intentseq": "00" * 9 + "30"}


def test_same_inputs_same_id():
    assert deterministic_event_id("m1", CD) == deterministic_event_id("m1", CD)


def test_is_valid_uuid():
    uuid.UUID(deterministic_event_id("m1", CD))


def test_different_mapping_different_id():
    assert deterministic_event_id("m1", CD) != deterministic_event_id("m2", CD)


def test_different_intentseq_different_id():
    other = dict(CD, intentseq="00" * 9 + "31")
    assert deterministic_event_id("m1", CD) != deterministic_event_id("m1", other)


def test_no_cd_identity_falls_back_to_random():
    a = deterministic_event_id("m1", None)
    b = deterministic_event_id("m1", None)
    uuid.UUID(a)
    assert a != b
