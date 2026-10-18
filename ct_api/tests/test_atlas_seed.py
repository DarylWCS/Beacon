import pytest
from httpx import AsyncClient, ASGITransport

from app.atlas import seed
from app.atlas.seed import (
    series_from, instantiate, LIBRARY, ALERTS, INITIAL_BOARD_SPECS, CARD_BUILDERS, FORM_TEMPLATES,
)
from app.main import app


def test_series_from_is_deterministic_and_matches_prototype():
    # Ported from data.jsx seriesFrom(7, 16, 90, 8, 0.25) — first three points.
    out = series_from(7, 16, 90, 8, 0.25)
    assert len(out) == 16
    assert out[:3] == [90, 91, 87]
    assert all(v >= 0 for v in out)


def test_instantiate_kpi_card():
    card = instantiate("otd")
    assert card["key"] == "otd"
    assert card["type"] == "kpi"
    assert card["title"] == "On-time delivery"
    assert card["span"] == 1
    assert card["data"]["value"] == "94.2"
    assert len(card["data"]["spark"]) == 16


def test_instantiate_form_card():
    card = instantiate("form-maintenance")
    assert card["key"] == "form-maintenance"
    assert card["type"] == "form"
    assert card["data"]["submitLabel"] == "Submit request"
    assert card["data"]["fields"][0]["k"] == "asset"


def test_instantiate_form_returns_independent_copies():
    a = instantiate("form-supplier")
    b = instantiate("form-supplier")
    a["data"]["fields"][0]["label"] = "MUTATED"
    assert b["data"]["fields"][0]["label"] == "Supplier name"


def test_instantiate_unknown_key_raises_keyerror():
    import pytest
    with pytest.raises(KeyError):
        instantiate("does-not-exist")


def test_library_and_alerts_shapes():
    keys = {item["key"] for group in LIBRARY for item in group["items"]}
    assert "otd" in keys and "form-maintenance" in keys
    assert len(ALERTS) == 5
    assert ALERTS[0]["sev"] == "high"
    assert len(ALERTS[0]["detail"]["stats"]) == 4
    assert len(INITIAL_BOARD_SPECS) == 3
    assert INITIAL_BOARD_SPECS[0]["name"] == "Daily operations"
    assert set(CARD_BUILDERS) and set(FORM_TEMPLATES) == {"supplier", "maintenance", "inventory"}


def test_blank_kpi_builder_present():
    spec = instantiate("blank_kpi")
    assert spec["type"] == "kpi"
    assert spec["data"].keys() >= {"value", "unit", "delta", "deltaLabel", "spark", "good", "foot"}


@pytest.mark.asyncio
async def test_blank_kpi_in_library(client):
    resp = await client.get("/api/v1/library")
    assert resp.status_code == 200
    keys = [it["key"] for group in resp.json() for it in group["items"]]
    assert "blank_kpi" in keys


@pytest.mark.asyncio
async def test_blank_report_card(client):
    """"Report" in the library adds an empty full-width table for the report picker."""
    keys = [it["key"] for group in (await client.get("/api/v1/library")).json() for it in group["items"]]
    assert "blank_report" in keys
    spec = instantiate("blank_report")
    assert spec["type"] == "table" and spec["span"] == 4
    assert spec["data"] == seed.BLANK_DATA["table"]


def test_blank_data_has_chart_types():
    # `table` joined the set when table cards became bindable to a stored query;
    # switching a card to a type with no blank shape would raise in update_card.
    # Every type a card can be switched to (CardUpdate.type) needs one; bullet joined with
    # the chart types of 2026-10-16.
    assert set(seed.BLANK_DATA) == {"kpi", "line", "bar", "donut", "table", "bullet", "heatmap", "stacked_bar",
                                    "waterfall", "insight"}
    assert seed.BLANK_DATA["table"] == {"cols": [], "rows": []}
    assert seed.BLANK_DATA["bar"] == {"labels": [], "values": []}
    assert seed.BLANK_DATA["donut"] == {"segments": []}
    assert seed.BLANK_DATA["line"] == {"labels": [], "series": []}
    assert set(seed.BLANK_DATA["kpi"].keys()) >= {"value", "unit", "delta", "spark", "good", "foot"}


def test_donut_is_no_longer_offered():
    keys = [i["key"] for g in seed.LIBRARY for i in g["items"]]
    assert "carriermix" not in keys
    assert all(i["icon"] != "donut" for g in seed.LIBRARY for i in g["items"])
    assert "donut" in seed.BLANK_DATA          # a stored donut card can still be edited
