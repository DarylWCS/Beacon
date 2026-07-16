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

    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    from auth import RateLimiter, get_client, allowed_datasets
    app.state.limiter = RateLimiter()

    import json as _json
    import time as _time

    @app.middleware("http")
    async def audit_middleware(request, call_next):
        if audit is None or not request.url.path.startswith("/v1/"):
            return await call_next(request)
        start = _time.monotonic()
        status, error_class = 500, ""
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        except Exception as e:
            error_class = e.__class__.__name__
            raise
        finally:
            ctx = getattr(request.state, "client", None)
            audit.record({
                "client_id": ctx.client_id if ctx else "",
                "client_name": ctx.name if ctx else "",
                "auth_method": "api_key" if ctx else "",
                "endpoint": request.url.path,
                "dataset": request.path_params.get("name", ""),
                "query_text": getattr(request.state, "audit_query", ""),
                "params": _json.dumps(dict(request.query_params)),
                "rows_returned": getattr(request.state, "audit_rows", 0), "bytes_sent": 0,
                "duration_ms": int((_time.monotonic() - start) * 1000),
                "status": status, "error_class": error_class,
                "source_ip": request.client.host if request.client else "",
            })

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

    from fastapi import HTTPException, Request
    from auth import require_dataset
    from queries import QueryParamError, build_dataset_sql
    from starlette.responses import StreamingResponse

    _FORMATS = {
        "csv": ("CSVWithNames", "text/csv; charset=utf-8"),
        "ndjson": ("JSONEachRow", "application/x-ndjson"),
    }

    def _stream_response(sql: str, binds: dict, fmt: str):
        if fmt not in _FORMATS:
            raise HTTPException(400, f"unknown format {fmt!r}; use json, csv, or ndjson")
        ch_fmt, media_type = _FORMATS[fmt]
        return StreamingResponse(ch.raw_stream(sql, binds, fmt=ch_fmt),
                                 media_type=media_type)

    @app.get("/v1/datasets/{name}")
    def read_dataset(name: str, request: Request, ctx=Depends(get_client)):
        d = catalog.get(name) if catalog else None
        if d is None:
            raise HTTPException(404, f"unknown dataset {name!r}")
        require_dataset(ctx, name)
        qp = dict(request.query_params)
        fmt = qp.pop("format", "json")
        try:
            sql, binds = build_dataset_sql(d, ch.database, qp, ctx.max_result_rows)
        except QueryParamError as e:
            raise HTTPException(400, str(e))
        if fmt != "json":
            return _stream_response(sql, binds, fmt)   # Task 11
        try:
            res = ch.query(sql, binds)
        except Exception as e:
            raise HTTPException(504, f"query failed: {e.__class__.__name__}")
        rows = [dict(zip(res.column_names, r)) for r in res.result_rows]
        request.state.audit_rows = len(rows)
        return {"meta": {"name": name, "row_count": len(rows)}, "data": rows}

    from pydantic import BaseModel
    from auth import require_sql
    from sqlguard import SqlValidationError, validate_sql

    class SqlRequest(BaseModel):
        query: str
        format: str = "json"

    @app.post("/v1/sql")
    def run_sql(body: SqlRequest, request: Request, ctx=Depends(get_client)):
        require_sql(ctx)
        request.state.audit_query = body.query  # Task 13 reads this
        auto_tables = set()
        for n in (catalog.names() if catalog else []):
            d = catalog.get(n)  # catalog may refresh between names() and get()
            if d is not None and d.kind in ("raw", "current"):
                auto_tables.add(n)
        allowed = set(allowed_datasets(ctx, sorted(auto_tables)))
        try:
            safe_sql = validate_sql(body.query, allowed, ctx.max_result_rows, ch.database)
        except SqlValidationError as e:
            raise HTTPException(400, str(e))
        if body.format != "json":
            return _stream_response(safe_sql, {}, body.format)
        try:
            res = ch.query(safe_sql, {})
        except Exception as e:
            raise HTTPException(504, f"query failed: {e.__class__.__name__}")
        rows = [dict(zip(res.column_names, r)) for r in res.result_rows]
        request.state.audit_rows = len(rows)
        return {"meta": {"row_count": len(rows)}, "data": rows}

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
