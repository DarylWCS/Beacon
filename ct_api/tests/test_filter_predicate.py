import pytest
from app.metrics.predicate import validate, compile_filter, PredicateError

FIELDS = {"warehouse", "pick_qty", "section", "company"}


@pytest.mark.parametrize("text", [
    "warehouse = '110'",
    "pick_qty > 0 AND (section IN ('01', '02') OR company != 'X')",
    "NOT (pick_qty = 1)",
    "\"Pick Qty\" >= 2.5",            # quoted name with a space slugs to pick_qty
    "warehouse <> 'A' and Company = 'MRPCO'",   # keywords are case-insensitive
    "",
    "   ",
])
def test_accepts_valid_predicates(text):
    validate(text, FIELDS)


@pytest.mark.parametrize("text", [
    "ghost = 1",                       # unknown field
    "toString(pick_qty) = '1'",        # function call
    "pick_qty = 1; DROP TABLE x",      # statement separator
    "pick_qty = 1 -- comment",
    "pick_qty IN (SELECT 1)",
    "(pick_qty = 1",                   # unbalanced
    "pick_qty",                        # bare identifier
    "pick_qty = ",                     # missing literal
    "1 = pick_qty",                    # literal on the left
    "pick_qty = warehouse",            # identifier on the right
    "pick_qty LIKE 'a%'",              # unsupported operator
])
def test_rejects_invalid_predicates(text):
    with pytest.raises(PredicateError):
        validate(text, FIELDS)


def test_compile_slugs_identifiers_and_quotes_strings():
    assert compile_filter("\"Pick Qty\" > 0 AND Warehouse = 'O''Hare'") == "(pick_qty > 0 AND warehouse = 'O''Hare')"
    assert compile_filter("section IN ('01','02')") == "section IN ('01', '02')"
    assert compile_filter("NOT (a = 1) OR b <> 2") == "(NOT (a = 1) OR b != 2)"
    assert compile_filter("") == ""
    assert compile_filter("   ") == ""


def test_compile_output_contains_only_safe_characters():
    out = compile_filter("\"Pick Qty\" > 0 AND company IN ('a', 'b''c')")
    # identifiers are slugs; literals are numbers or single-quoted strings
    assert "\"" not in out
    assert out.count("'") % 2 == 0
