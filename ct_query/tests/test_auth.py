import hashlib

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from auth import ClientContext, RateLimiter, allowed_datasets, require_dataset, require_sql
from config import Config
from main import create_app

KEY = "ctq_testkey123456"
KEY_HASH = hashlib.sha256(KEY.encode()).hexdigest()


class FakeRegistry:
    def __init__(self, clients):  # {key_hash: client-dict}
        self._c = clients
    def lookup(self, h):
        return self._c.get(h)
    def count(self):
        return len(self._c)


def make_ctx(scopes):
    return ClientContext(client_id="c1", name="t", scopes=scopes,
                         rate_limit_per_min=120, max_result_rows=1000)


def test_scope_checks():
    require_dataset(make_ctx(["dataset:*"]), "task_completed_raw")
    require_dataset(make_ctx(["dataset:task_completed_raw"]), "task_completed_raw")
    with pytest.raises(HTTPException) as e:
        require_dataset(make_ctx(["dataset:other"]), "task_completed_raw")
    assert e.value.status_code == 403
    require_sql(make_ctx(["sql"]))
    with pytest.raises(HTTPException):
        require_sql(make_ctx(["dataset:*"]))


def test_allowed_datasets():
    names = ["a_raw", "b_raw"]
    assert allowed_datasets(make_ctx(["dataset:*"]), names) == names
    assert allowed_datasets(make_ctx(["dataset:b_raw"]), names) == ["b_raw"]


def test_rate_limiter_window():
    rl = RateLimiter()
    assert rl.allow("c1", 2, now=100.0)
    assert rl.allow("c1", 2, now=101.0)
    assert not rl.allow("c1", 2, now=102.0)
    assert rl.allow("c1", 2, now=161.0)  # next minute window


def _app_with(clients):
    app = create_app(Config(), registry=FakeRegistry(clients))
    # /whoami is added in this task for auth integration testing
    return TestClient(app)


def test_401_and_200_via_whoami():
    good = {KEY_HASH: {"id": "c1", "name": "t", "scopes": ["sql"],
                       "rate_limit_per_min": 120, "max_result_rows": 1000}}
    c = _app_with(good)
    assert c.get("/v1/whoami").status_code == 401
    assert c.get("/v1/whoami", headers={"X-API-Key": "ctq_wrong"}).status_code == 401
    r = c.get("/v1/whoami", headers={"X-API-Key": KEY})
    assert r.status_code == 200
    assert r.json() == {"client_id": "c1", "name": "t", "scopes": ["sql"]}
