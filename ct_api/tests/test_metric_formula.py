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


# --- functions ---------------------------------------------------------------


def test_if_guards_division():
    f = "IF(total > 0, cost / total, 0)"
    assert evaluate(f, {"total": 0, "cost": 10}) == 0.0
    assert evaluate(f, {"total": 4, "cost": 10}) == 2.5
    assert referenced_accumulator_ids(f) == {"total", "cost"}   # IF is not an id


def test_if_condition_may_use_and_or_not():
    assert evaluate("IF(a > 0 and b > 0, 1, 2)", {"a": 1, "b": 1}) == 1.0
    assert evaluate("IF(a > 0 or b > 0, 1, 2)", {"a": 0, "b": 1}) == 1.0
    assert evaluate("IF(not (a > 0), 1, 2)", {"a": 0}) == 1.0


def test_if_none_condition_is_none():
    assert evaluate("IF(a > 0, 1, 2)", {"a": None}) is None


def test_clamp_min_max_abs():
    assert evaluate("CLAMP(100 - x, 0, 100)", {"x": 130}) == 0.0
    assert evaluate("CLAMP(100 - x, 0, 100)", {"x": 15}) == 85.0
    assert evaluate("MIN(a, b, 3)", {"a": 5, "b": 4}) == 3.0
    assert evaluate("MAX(a, b)", {"a": 5, "b": 4}) == 5.0
    assert evaluate("ABS(a - b)", {"a": 1, "b": 4}) == 3.0
    assert evaluate("clamp(x, 0, 1)", {"x": 0.5}) == 0.5          # case-insensitive


def test_function_none_argument_propagates():
    assert evaluate("MAX(a, b)", {"a": None, "b": 1}) is None


@pytest.mark.parametrize("bad", [
    "IF(a, b)",                 # arity
    "CLAMP(a, 0)",
    "ABS(a, b)",
    "SQRT(a)",                  # unknown function
    "a > b",                    # comparison outside IF
    "IF(a > 0, b > 0, 1)",      # comparison in a value position
    "IF(a > 0, 1, 2, 3)",
    "IF(cond=a, 1, 2)",         # keyword argument
    "not a",                    # not outside IF
])
def test_rejects_bad_functions(bad):
    with pytest.raises(FormulaError):
        referenced_accumulator_ids(bad)
