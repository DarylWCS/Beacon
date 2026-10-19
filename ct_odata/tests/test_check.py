from datetime import datetime, timezone

import check
from config import Config
from settings import Settings


class Cat:
    def __init__(self, **health):
        self.h = {"entity_sets": 81, "last_catalog_refresh": "2026-10-19T00:00:00+00:00",
                  "skipped": [], "dropped_columns": {}, "catalog_error": None, **health}

    def health(self):
        return self.h


def settings(**over):
    s = Settings(Config())
    s.load({"tenant_id": 1, "tenant_problem": None, "views": [], "measures": [], **over})
    return s


def test_all_good():
    r = check.evaluate(Cat(), settings())
    assert r["ok"] and r["problems"] == [] and r["entity_sets"] == 81 and r["tenant_problem"] is None


def test_problems_listed():
    r = check.evaluate(Cat(skipped=[{"set": "kv_orphan", "reason": "no measure in ct-api defines this kv_ view"}],
                           dropped_columns={"rv_x": ["tags Array(String)"]}), settings())
    assert not r["ok"]
    assert r["problems"] == ["kv_orphan is not served: no measure in ct-api defines this kv_ view.",
                             "rv_x hides column(s) with no OData type: tags Array(String)."]


def test_no_tenant_and_no_catalogue():
    r = check.evaluate(Cat(last_catalog_refresh=None, entity_sets=0),
                       settings(tenant_id=None, tenant_problem="no OData connection designated"))
    assert r["tenant_problem"] == "no OData connection designated"
    assert r["problems"][0].startswith("The OData API is serving no data")
    assert "has not loaded" in r["problems"][1]


def test_run_check_posts_to_ct_api(monkeypatch):
    sent = {}

    class Resp:
        def raise_for_status(self):
            pass
    monkeypatch.setattr(check.requests, "post", lambda url, json, headers, timeout: sent.update(url=url, body=json) or Resp())
    check.run_check(Config(), Cat(), settings())
    assert sent["url"].endswith("/odata/check") and sent["body"]["ok"] is True


def test_report_failure_does_not_raise(monkeypatch):
    monkeypatch.setattr(check.requests, "post", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert check.run_check(Config(), Cat(), settings())["ok"] is True


def test_seconds_until():
    now = datetime(2026, 10, 19, 22, 0, tzinfo=timezone.utc)          # 00:00 in Johannesburg
    assert check.seconds_until("02:45", "Africa/Johannesburg", now) == 2.75 * 3600
    assert check.seconds_until("23:00", "UTC", now) == 3600
    assert check.seconds_until("21:00", "UTC", now) == 23 * 3600
