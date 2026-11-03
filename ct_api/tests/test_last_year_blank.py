"""Last year without history is blank, not zero (CSNX-15260).

Pick history starts on 28 Jun 2026, so until 28 Jun 2027 a year earlier has no rows.
GET /values used to report that as value_ly 0 and a series of zeros, which a line card
drew as a grey "Last year" line along the bottom.
"""
from datetime import datetime

import pytest

from app.models.metric import Metric
from tests.test_values import Recorder, _get, measure, _tenant  # noqa: F401 -- fixture

NOW = datetime(2026, 10, 15, 9, 0)


class LastYear(Recorder):
    """Answers this year's series from `series`, and the year-earlier series from `ly`."""

    def __init__(self, ly=(), **kw):
        super().__init__(**kw)
        self.ly = list(ly)

    def __call__(self, sql, params):
        start = params.get("start")
        if "WITH FILL" in sql and isinstance(start, datetime) and start.year < NOW.year:
            self.sql.append((sql, params))
            return self.ly
        return super().__call__(sql, params)


@pytest.fixture
def fixed_now(monkeypatch):
    import app.metrics.service as svc
    monkeypatch.setattr(svc, "local_now", lambda tz: NOW)


async def _metric(db_session, metric_id):
    db_session.add_all([measure("p"), Metric(id=metric_id, display_name="P", formula="p", unit="")])
    await db_session.commit()


@pytest.mark.asyncio
async def test_no_rows_a_year_earlier_is_blank(client, db_session, fixed_now):
    await _metric(db_session, "nohist")
    # totals in query order: the window, the previous window, the window a year earlier
    rec = LastYear(totals={"kv_p": [110, 100, 0]},
                   series={"kv_p": [("b1", 50.0, 1), ("b2", 60.0, 1)]}, ly=[])
    body = (await _get(client, "/api/v1/values?metric=nohist&window=2h&bucket=1h&compare=last_year",
                       rec)).json()
    assert body["value"] == 110.0
    assert body["value_ly"] is None and body["delta_yoy"] is None
    assert body["series_ly"] == []


@pytest.mark.asyncio
async def test_a_bucket_without_rows_a_year_earlier_is_a_gap(client, db_session, fixed_now):
    await _metric(db_session, "parthist")
    rec = LastYear(totals={"kv_p": [110, 100, 5]},
                   series={"kv_p": [("b1", 50.0, 1), ("b2", 60.0, 1)]},
                   ly=[("b1", 0.0, 0), ("b2", 5.0, 1)])
    body = (await _get(client, "/api/v1/values?metric=parthist&window=2h&bucket=1h&compare=last_year",
                       rec)).json()
    assert body["value_ly"] == 5.0 and body["delta_yoy"] == 2100.0
    assert body["series_ly"] == [None, 5.0]


@pytest.mark.asyncio
async def test_a_real_zero_a_year_earlier_stays_zero(client, db_session, fixed_now):
    await _metric(db_session, "zerohist")
    rec = LastYear(totals={"kv_p": [110, 100, 0]},
                   series={"kv_p": [("b1", 50.0, 1), ("b2", 60.0, 1)]},
                   ly=[("b1", 0.0, 1), ("b2", 0.0, 1)])
    body = (await _get(client, "/api/v1/values?metric=zerohist&window=2h&bucket=1h&compare=last_year",
                       rec)).json()
    assert body["value_ly"] == 0.0 and body["delta_yoy"] is None
    assert body["series_ly"] == [0.0, 0.0]
