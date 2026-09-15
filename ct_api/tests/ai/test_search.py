"""Catalogue search ranking.

At 120+ tables, picking the right table is the dominant failure mode, so these cases
are about ordering rather than mere recall: the right answer has to come first.
"""
import pytest

from app.ai.search import Hit, rank_hits, score_hit, tokenize


def T(kind, ref, name, label, context="", text=""):
    return Hit(kind=kind, ref=ref, name=name, label=label,
               context=context, search_text=(text or f"{name} {label} {context}").lower())


PICK = T("table", "ct_events.perform_a_pick_raw", "perform_a_pick_raw",
         "ct_events.perform_a_pick_raw", "one row per pick event in the warehouse")
TASK = T("table", "ct_master.v_scwt_task", "v_scwt_task",
         "ct_master.v_scwt_task", "current state of every warehouse task")
BOOKING = T("table", "ct_master.scwt_booking_delay", "scwt_booking_delay",
            "ct_master.scwt_booking_delay", "recorded delays against inbound bookings")
ITEM = T("table", "ct_master.item_master_current", "item_master_current",
         "ct_master.item_master_current", "item master, latest state per item")
PICK_QTY = T("column", "ct_events.perform_a_pick_raw#pick_qty", "pick_qty",
             "perform_a_pick_raw.pick_qty", "quantity picked")
WAREHOUSE = T("column", "ct_events.perform_a_pick_raw#warehouse", "warehouse",
              "perform_a_pick_raw.warehouse", "warehouse code")
PR_TERM = T("term", "PR", "PR", "PR", "Planned Receipt: an inbound receipt planned "
                                      "against a warehouse")
ALL = [PICK, TASK, BOOKING, ITEM, PICK_QTY, WAREHOUSE, PR_TERM]


# ------------------------------------------------------------------ tokenize

def test_tokenize_drops_stopwords_and_short_tokens():
    assert tokenize("how many of the picks") == ["picks"]


def test_tokenize_splits_snake_case_and_camel_case():
    assert tokenize("pick_qty") == ["pick", "qty"]
    assert tokenize("pickQty") == ["pick", "qty"]


def test_tokenize_empty_and_stopwords_only():
    assert tokenize("") == []
    assert tokenize("show me the") == []


# ------------------------------------------------------------------ ranking

def test_exact_column_name_wins_outright():
    """A user asking for pick_qty means that column, not a table that mentions it."""
    out = rank_hits("pick_qty", ALL)
    assert out[0] is PICK_QTY


def test_table_ranks_above_unrelated_tables():
    out = rank_hits("picks by warehouse", ALL)
    assert PICK in out[:3]
    assert BOOKING not in out[:3]


def test_glossary_term_surfaces_for_its_abbreviation():
    out = rank_hits("how many PRs arrived", ALL)
    assert out[0] is PR_TERM


def test_no_match_returns_empty():
    assert rank_hits("cryptocurrency", ALL) == []


def test_empty_query_returns_empty():
    assert rank_hits("", ALL) == []
    assert rank_hits("show me the", ALL) == []


def test_limit_is_respected():
    assert len(rank_hits("warehouse", ALL, limit=2)) <= 2


def test_ordering_is_stable_for_equal_scores():
    a = T("table", "ct.aaa", "zzz_table", "ct.zzz_table", "widget")
    b = T("table", "ct.bbb", "yyy_table", "ct.yyy_table", "widget")
    first = [h.ref for h in rank_hits("widget", [a, b])]
    second = [h.ref for h in rank_hits("widget", [b, a])]
    assert first == second, "input order must not affect output order"


def test_all_tokens_matching_beats_a_partial_match():
    both = T("table", "ct.both", "pick_warehouse", "ct.pick_warehouse", "picks by warehouse")
    one = T("table", "ct.one", "pick_only", "ct.pick_only", "picks")
    out = rank_hits("pick warehouse", [one, both])
    assert out[0] is both


def test_booking_question_does_not_return_the_pick_table_first():
    """Schema selection: a confusable sibling must not outrank the right table."""
    out = rank_hits("delays against inbound bookings", ALL)
    assert out[0] is BOOKING


def test_score_is_zero_when_nothing_matches():
    assert score_hit(tokenize("nonsense"), PICK) == 0


def test_substring_match_scores_below_whole_word():
    whole = T("table", "ct.w", "ship", "ct.ship", "shipment header")
    part = T("table", "ct.p", "relationship", "ct.relationship", "unrelated")
    toks = tokenize("ship")
    assert score_hit(toks, whole) > score_hit(toks, part)


@pytest.mark.parametrize("query,expected", [
    ("pick quantity", PICK_QTY),
    ("warehouse task", TASK),
    ("item master", ITEM),
])
def test_representative_questions(query, expected):
    assert rank_hits(query, ALL)[0] is expected


@pytest.mark.parametrize("plural,singular", [
    ("picks", "pick"),
    ("PRs", "PR"),
    ("quantities", "quantity"),
    ("statuses", "status"),
])
def test_plural_questions_match_singular_schema_names(plural, singular):
    """Schemas are named in the singular; people ask in the plural."""
    from app.ai.search import _variants, tokenize as tk
    tok = tk(plural)[0]
    assert singular.lower() in _variants(tok)


def test_plural_does_not_break_double_s_words():
    from app.ai.search import _variants
    assert _variants("address") == ("address",)
