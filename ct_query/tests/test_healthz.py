from fastapi.testclient import TestClient

from config import Config
from main import create_app


def test_healthz_no_auth_required():
    app = create_app(Config())
    r = TestClient(app).get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "clickhouse" in body and "audit_buffer" in body
