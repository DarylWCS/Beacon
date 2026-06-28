import pytest
from app.metrics.formula import referenced_accumulator_ids, evaluate, FormulaError


def test_referenced_ids():
    assert referenced_accumulator_ids("picks / labor_hours") == {"picks", "labor_hours"}
    assert referenced_accumulator_ids("a + b * (c - d)") == {"a", "b", "c", "d"}
    assert referenced_accumulator_ids("42") == set()


def test_evaluate_arithmetic():
    assert evaluate("a + b", {"a": 2, "b": 3}) == 5
    assert evaluate("a / b", {"a": 10, "b": 4}) == 2.5
    assert evaluate("a * 60", {"a": 2}) == 120
    assert evaluate("-a + b", {"a": 1, "b": 5}) == 4


def test_evaluate_div_by_zero_is_none():
    assert evaluate("a / b", {"a": 1, "b": 0}) is None


def test_evaluate_none_operand_propagates():
    assert evaluate("a / b", {"a": None, "b": 2}) is None


def test_evaluate_missing_id_raises():
    with pytest.raises(FormulaError):
        evaluate("a + b", {"a": 1})


@pytest.mark.parametrize("bad", [
    "__import__('os')",
    "a.b",
    "f(a)",
    "a ** b",
    "[a]",
    "a if b else c",
    "'string'",
])
def test_rejects_unsafe_nodes(bad):
    with pytest.raises(FormulaError):
        referenced_accumulator_ids(bad)


def test_evaluate_rejects_unsafe_node():
    with pytest.raises(FormulaError):
        evaluate("f(a)", {"a": 1})


def test_evaluate_unary_none_propagates():
    assert evaluate("-a", {"a": None}) is None
