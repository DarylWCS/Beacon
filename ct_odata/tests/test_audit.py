import ast
from pathlib import Path

from fastapi import Depends
from fastapi.testclient import TestClient

import audit
from auth import get_client
from config import Config
from main import create_app
from tests.fakes import KEY, FakeCh, FakeRegistry, basic, client_row

CT_QUERY_AUDIT = Path(__file__).resolve().parents[2] / "ct_query" / "audit.py"


def _assigned(path: Path, name: str):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")


def test_same_table_as_ct_query():
    """Both services write api_audit_log; a column drift would break the other's inserts."""
    assert audit.COLUMNS == _assigned(CT_QUERY_AUDIT, "COLUMNS")
    assert audit.AUDIT_DDL == _assigned(CT_QUERY_AUDIT, "AUDIT_DDL")


class Recorder:
    def __init__(self):
        self.rows = []

    def record(self, entry):
        self.rows.append(entry)

    def stats(self):
        return {"pending": len(self.rows)}


def test_every_odata_call_is_audited():
    rec = Recorder()
    cfg = Config()
    cfg.trust_proxy = True
    app = create_app(cfg, registry=FakeRegistry(client_row()), audit=rec)

    @app.get("/odata/v1/_probe/me")
    def probe(ctx=Depends(get_client)):
        return {}
    c = TestClient(app)
    c.get("/odata/v1/_probe/me?$top=5", headers={**basic("powerbi", KEY), "X-Forwarded-For": "203.0.113.9"})
    c.get("/odata/v1/_probe/me")                       # unauthenticated: audited too
    c.get("/healthz")                               # not under /odata/v1: not audited
    assert len(rec.rows) == 2
    ok, denied = rec.rows
    assert (ok["client_name"], ok["auth_method"], ok["status"], ok["source_ip"]) \
        == ("powerbi", "basic", 200, "203.0.113.9")
    assert ok["endpoint"] == "/odata/v1/_probe/me" and '"$top": "5"' in ok["params"]
    assert (denied["client_name"], denied["status"]) == ("", 401)


def test_forwarded_for_ignored_without_trust_proxy():
    rec = Recorder()
    app = create_app(Config(), registry=FakeRegistry(client_row()), audit=rec)
    TestClient(app).get("/odata/v1/x", headers={"X-Forwarded-For": "203.0.113.9"})
    assert rec.rows[0]["source_ip"] != "203.0.113.9"


def test_buffer_flushes_to_api_audit_log():
    ch = FakeCh()
    buf = audit.AuditBuffer(Config(), ch)
    buf.record({"client_id": "c1", "endpoint": "/odata/v1/kv_x", "status": 200})
    buf.flush()
    table, rows, cols = ch.inserted[0]
    assert table == "api_audit_log" and cols == audit.COLUMNS and len(rows) == 1
