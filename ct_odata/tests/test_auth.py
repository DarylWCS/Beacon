import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from auth import (DETAIL, DIMENSION, FACT, MEASURES, ClientContext, RateLimiter, can_see,
                  get_client, require)
from config import Config
from errors import ODataError
from main import create_app
from tests.fakes import KEY, FakeRegistry, basic, client_row


def app_with_probe(*rows):
    app = create_app(Config(), registry=FakeRegistry(*rows))

    @app.get("/odata/v1/_probe/me")
    def probe(ctx=Depends(get_client)):
        return {"name": ctx.name, "auth": ctx.auth_method, "page": ctx.odata_page_size}
    return TestClient(app)


def test_basic_good_key():
    r = app_with_probe(client_row()).get("/odata/v1/_probe/me", headers=basic("powerbi", KEY))
    assert r.status_code == 200
    assert r.json() == {"name": "powerbi", "auth": "basic", "page": 10_000}
    assert r.headers["OData-Version"] == "4.0"


def test_x_api_key_still_works():
    r = app_with_probe(client_row()).get("/odata/v1/_probe/me", headers={"X-API-Key": KEY})
    assert r.status_code == 200 and r.json()["auth"] == "api_key"


@pytest.mark.parametrize("headers", [
    {},                                                     # nothing: the sign-in prompt
    basic("powerbi", "wrong"),                              # bad key
    basic("someone-else", KEY),                             # good key, other client's name
    {"Authorization": "Basic not-base64!"},                 # malformed
    basic("powerbi", ""),                                   # no password
])
def test_unauthenticated_asks_for_basic(headers):
    r = app_with_probe(client_row()).get("/odata/v1/_probe/me", headers=headers)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith('Basic realm="Control Tower"')
    assert r.headers["OData-Version"] == "4.0"
    assert r.json()["error"]["code"] == "unauthenticated"


def test_rate_limit_is_an_odata_429():
    c = app_with_probe(client_row(rate_limit_per_min=2))
    codes = [c.get("/odata/v1/_probe/me", headers=basic("powerbi", KEY)).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_unknown_path_is_an_odata_404():
    r = app_with_probe(client_row()).get("/odata/v1/nope/deeper")
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_set"


def test_rate_limiter_windows():
    rl = RateLimiter()
    assert rl.allow("a", 1, now=60) and not rl.allow("a", 1, now=61)
    assert rl.allow("a", 1, now=120)


def ctx(scopes):
    return ClientContext(client_id="c", name="t", scopes=scopes, rate_limit_per_min=1,
                         odata_page_size=1, max_window_days=1, tenant_db="ct_reporting",
                         auth_method="basic")


def test_scope_matrix():
    m = ctx(["odata:measures"])
    assert can_see(m, "kv_x", MEASURES) and can_see(m, "dv_item", DIMENSION)
    assert not can_see(m, "dv_task", FACT) and not can_see(m, "rv_task", DETAIL)
    d = ctx(["odata:dimensions"])
    assert can_see(d, "dv_item", DIMENSION) and not can_see(d, "kv_x", MEASURES)
    one = ctx(["odata:detail:rv_scwt_task"])
    assert can_see(one, "rv_scwt_task", DETAIL) and not can_see(one, "rv_vendor", DETAIL)
    assert not can_see(one, "dv_item", DIMENSION)
    every = ctx(["odata:detail:*"])
    assert can_see(every, "dv_task", FACT) and can_see(every, "rv_vendor", DETAIL)
    assert not can_see(ctx(["dataset:*", "sql"]), "kv_x", MEASURES)


def test_require_names_the_scope():
    with pytest.raises(ODataError) as e:
        require(ctx(["odata:measures"]), "dv_task", FACT)
    assert e.value.status == 403 and "odata:detail:dv_task" in e.value.message
