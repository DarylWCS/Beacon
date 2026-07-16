"""App factory and entrypoint for ct-query.

create_app() takes injectable collaborators so tests can pass fakes; run()
builds the real ones (registry/catalog refresh threads, ClickHouse client,
audit buffer) and serves with uvicorn.
"""

import logging

from fastapi import FastAPI, Depends

from config import Config

logger = logging.getLogger(__name__)


def create_app(cfg: Config, registry=None, catalog=None, ch=None, audit=None) -> FastAPI:
    app = FastAPI(title="CT Query API", version="0.1.0")
    app.state.cfg = cfg
    app.state.registry = registry
    app.state.catalog = catalog
    app.state.ch = ch
    app.state.audit = audit

    from auth import RateLimiter, get_client, allowed_datasets
    app.state.limiter = RateLimiter()

    @app.get("/healthz")
    def healthz():
        ch_ok = bool(ch) and ch.ping()
        return {
            "status": "ok",
            "clickhouse": {"reachable": ch_ok,
                           "target": ch.describe_target() if ch else None},
            "audit_buffer": audit.stats() if audit else None,
            "clients_loaded": registry.count() if registry else 0,
        }

    @app.get("/v1/whoami")
    def whoami(ctx=Depends(get_client)):
        return {"client_id": ctx.client_id, "name": ctx.name, "scopes": ctx.scopes}

    @app.get("/v1/datasets")
    def list_datasets(ctx=Depends(get_client)):
        names = allowed_datasets(ctx, catalog.names()) if catalog else []
        out = []
        for n in names:
            d = catalog.get(n)
            if d is None:  # catalog refreshed between names() and get()
                continue
            out.append({"name": d.name, "kind": d.kind, "description": d.description,
                        "columns": [{"name": c, "type": t} for c, t in d.columns],
                        "params": d.params})
        return out

    return app


def run() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = Config()
    # Later tasks flesh these out; keep imports local so the skeleton runs.
    from registry import ClientRegistry
    from catalog import Catalog
    from chclient import ChClient
    from audit import AuditBuffer

    ch = ChClient(cfg)
    ch.resolve()
    registry = ClientRegistry(cfg)
    catalog = Catalog(cfg)
    audit = AuditBuffer(cfg, ch)
    registry.start()
    catalog.start()
    audit.start()

    app = create_app(cfg, registry=registry, catalog=catalog, ch=ch, audit=audit)

    import uvicorn
    uvicorn.run(app, host=cfg.api_host, port=cfg.api_port)


if __name__ == "__main__":
    run()
