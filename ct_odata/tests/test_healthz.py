from fastapi.testclient import TestClient

from config import Config
from main import create_app
from settings import Settings
from tests.fakes import FakeCh, FakeRegistry, client_row
from tests.test_settings import RESOLVED


def _health(**kw):
    return TestClient(create_app(Config(), **kw)).get("/healthz").json()


def test_shape_without_collaborators():
    body = _health()
    assert body["status"] == "ok"
    assert body["tenant_id"] is None and body["tenant_problem"] == "no settings"
    assert body["odata"] == {"entity_sets": 0, "last_catalog_refresh": None, "skipped": [],
                             "page_size_ok": None}


def test_tenant_and_page_size():
    s = Settings(Config())
    s.load(RESOLVED)
    reg = FakeRegistry(client_row(odata_page_size=50_000))
    ok = FakeCh({"max_result_rows": (["value"], [("50001",)])})
    body = _health(settings=s, registry=reg, ch=ok)
    assert body["tenant_id"] == 1 and body["tenant_problem"] is None
    assert body["odata"]["page_size_ok"] is True
    assert body["clickhouse"]["data"]["target"]["username"] == "ct_odata_reader"

    short = FakeCh({"max_result_rows": (["value"], [("10000",)])})
    assert _health(settings=s, registry=reg, ch=short)["odata"]["page_size_ok"] is False
    unlimited = FakeCh({"max_result_rows": (["value"], [("0",)])})
    assert _health(settings=s, registry=reg, ch=unlimited)["odata"]["page_size_ok"] is True
