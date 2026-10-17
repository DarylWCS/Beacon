"""Sparkline columns drawn as a line or as bars, in query tables and in reports."""
import pytest

from app.atlas.query_shapes import shape_result
from app.schemas.atlas import QueryBinding
from app.schemas.report import ReportColumn


def test_a_spark_column_keeps_its_numbers_in_a_query_table():
    cols = [{"k": "section", "label": "Section"}, {"k": "trend", "label": "Trend", "type": "spark", "spark_style": "bar"}]
    out = shape_result("table", ["section", "trend"], [{"section": "01", "trend": [1, 2.5, None]}], {}, cols)
    assert out["rows"][0] == {"section": "01", "trend": [1.0, 2.5, 0.0]}
    assert out["cols"][1]["spark_style"] == "bar"
    # anything that is not an array is an empty sparkline, not text
    assert shape_result("table", ["trend"], [{"trend": None}], {}, cols[1:])["rows"][0]["trend"] == []


def test_table_columns_keep_type_and_style_when_saved():
    b = QueryBinding(sql="SELECT 1", columns=[{"k": "t", "label": "T", "type": "spark", "spark_style": "bar"}])
    assert b.model_dump()["columns"][0] == {"k": "t", "label": "T", "align": None, "mono": None,
                                            "type": "spark", "spark_style": "bar"}
    with pytest.raises(ValueError):
        QueryBinding(sql="SELECT 1", columns=[{"k": "t", "label": "T", "spark_style": "pie"}])


def test_a_report_sparkline_can_be_bars():
    c = ReportColumn(k="trend", label="Trend", format="spark", spark_style="bar")
    assert c.spark_style == "bar"
    assert ReportColumn(k="x", label="X", format="spark").spark_style is None      # a line


@pytest.mark.asyncio
async def test_the_assistant_makes_a_real_spark_column(db_session):
    from app.ai.ch_ai import ChResult
    from app.ai.tools import ToolContext
    from app.ai.tools.sql import create_table_card
    from app.models.ai_catalog import AiCatalogTable
    from app.models.atlas import Board, Card

    db_session.add(AiCatalogTable(database="ct_reporting", table_name="dv_assignment", kind="other"))
    db_session.add(Board(id="b1", name="Ops", owner="maya"))
    await db_session.commit()

    def ch(sql, params=None):
        return ChResult(("section", "rates"), [("01", [110.5, 98.0, 120.25])], 1)
    ctx = ToolContext(db=db_session, ch_ai=ch, owner="maya", board_id="b1")
    out = await create_table_card(ctx, board_id="b1", title="By section",
                                  sql="SELECT section_code AS section, [1.0] AS rates FROM ct_reporting.dv_assignment",
                                  columns=[{"k": "section", "label": "Section"},
                                           {"k": "rates", "label": "Rate, 10 days", "type": "spark", "spark_style": "bar"}])
    assert out.get("created") == "card", out
    card = await db_session.get(Card, out["card_id"])
    assert card.query_binding["columns"][1]["type"] == "spark"
    assert card.data["rows"][0]["rates"] == [110.5, 98.0, 120.25]
