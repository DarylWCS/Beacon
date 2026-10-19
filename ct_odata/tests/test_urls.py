from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from config import Config
from urls import service_root


def _root(cfg, headers=None):
    app = FastAPI()

    @app.get("/odata/v1/")
    def root(request: Request):
        return {"root": service_root(request, cfg)}
    return TestClient(app).get("/odata/v1/", headers=headers or {}).json()["root"]


def test_root_from_request():
    assert _root(Config()) == "http://testserver/odata/v1"


def test_forwarded_only_when_trusted():
    fwd = {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "api.example.com"}
    assert _root(Config(), fwd) == "http://testserver/odata/v1"
    cfg = Config()
    cfg.trust_proxy = True
    assert _root(cfg, fwd) == "https://api.example.com/odata/v1"


def test_public_url_wins():
    cfg = Config()
    cfg.public_url = "https://api.wwchain.example/odata/v1"
    assert _root(cfg) == "https://api.wwchain.example/odata/v1"
