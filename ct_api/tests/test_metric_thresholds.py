import pytest
from pydantic import ValidationError

from app.metrics.thresholds import ThresholdError, evaluate, parse_rule, parse_thresholds
from app.schemas.metric import MetricCreate, ThresholdSchema

FILL = {"red": "< 95", "amber": "< 98", "green": ">= 98"}


@pytest.mark.parametrize("text,expected", [
    ("< 95", ("<", 95.0)), ("<=95", ("<=", 95.0)), (" >= 98.5 ", (">=", 98.5)),
    ("> -1", (">", -1.0)), ("= 0", ("=", 0.0)),
])
def test_parse_rule(text, expected):
    assert parse_rule(text) == expected


@pytest.mark.parametrize("text", ["below 95", "95", "<", "< 9 5", "!= 3", "<> 3", "< 95%", ""])
def test_parse_rule_rejects(text):
    with pytest.raises(ThresholdError):
        parse_rule(text)


def test_parse_thresholds_skips_blank_bands():
    assert parse_thresholds({"red": "< 95", "amber": "", "green": None}) == {"red": ("<", 95.0)}


@pytest.mark.parametrize("value,band", [(90, "red"), (95, "amber"), (97.9, "amber"), (98, "green"), (100, "green")])
def test_evaluate_first_matching_band_wins(value, band):
    assert evaluate(value, FILL) == band


def test_evaluate_none_cases():
    assert evaluate(None, FILL) is None
    assert evaluate(50, None) is None
    assert evaluate(50, {"red": "< 10"}) is None            # no band holds
    assert evaluate(50, {"red": "banana"}) is None          # stale bad rule: no colour, no error


def test_schema_rejects_free_text():
    with pytest.raises(ValidationError) as e:
        ThresholdSchema(red="below target")
    assert "red" in str(e.value)


def test_schema_accepts_and_strips():
    assert ThresholdSchema(red=" < 95 ", amber="", green=">= 98").red == "< 95"


def test_metric_display_name_cannot_hold_brackets():
    with pytest.raises(ValidationError):
        MetricCreate(id="m", display_name="Fill [qty]", formula="a")
