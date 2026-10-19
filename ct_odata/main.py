"""App factory and entrypoint for ct-odata, the OData v4 read service over ct_reporting.

Design: docs/superpowers/specs/2026-10-19-control-tower-odata-api-design.md.
create_app() takes injectable collaborators so tests can pass fakes; run() builds the
real ones (client registry, settings poll, ClickHouse connections, audit buffer) and
serves with uvicorn.
"""

import json
import logging
import time

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from config import Config
from errors import STATUS_CODES, ODataError
from urls import SERVICE_PATH, client_ip, service_root

logger = logging.getLogger(__name__)

ODATA_HEADERS = {"OData-Version": "4.0"}


def _error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status,
                        headers={**ODATA_HEADERS, **(headers or {})})


def page_size_ok(ch, registry) -> bool | None:
    """Can the data user return the largest page + 1 rows (spec D14)? None: unknown."""
    if ch is None or not ch.available:
        return None
    try:
        rows = ch.query("SELECT value FROM system.settings WHERE name = 'max_result_rows'").result_rows
    except Exception:
        return None
    limit = int(rows[0][0]) if rows else 0
    if limit == 0:
        return True
    largest = max((c.get("odata_page_size", 10_000) for c in (registry.all() if registry else [])),
                  default=10_000)
    return limit >= largest + 1


def create_app(cfg: Config, registry=None, settings=None, catalog=None, ch=None,
               audit_ch=None, audit=None) -> FastAPI:
    app = FastAPI(title="Control Tower OData API", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.cfg = cfg
    app.state.registry = registry
    app.state.settings = settings
    app.state.catalog = catalog
    app.state.ch = ch
    app.state.audit = audit

    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    from auth import RateLimiter
    app.state.limiter = RateLimiter()

    @app.exception_handler(ODataError)
    async def odata_error(request: Request, exc: ODataError):
        return _error(exc.status, exc.code, exc.message, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = STATUS_CODES.get(exc.status_code, "error")
        message = exc.detail if isinstance(exc.detail, str) else json.dumps(exc.detail)
        if exc.status_code == 404:
            message = f"no such resource: {request.url.path}"
        return _error(exc.status_code, code, message, getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return _error(400, "bad_request", str(exc.errors()[:3]))

    @app.middleware("http")
    async def audit_middleware(request, call_next):
        if not request.url.path.startswith(SERVICE_PATH):
            return await call_next(request)
        start = time.monotonic()
        status, error_class = 500, ""
        try:
            response = await call_next(request)
            status = response.status_code
            for k, v in ODATA_HEADERS.items():
                response.headers.setdefault(k, v)
            return response
        except Exception as e:
            error_class = e.__class__.__name__
            raise
        finally:
            if audit is not None:
                ctx = getattr(request.state, "client", None)
                audit.record({
                    "client_id": ctx.client_id if ctx else "",
                    "client_name": ctx.name if ctx else "",
                    "auth_method": ctx.auth_method if ctx else "",
                    "endpoint": request.url.path,
                    "dataset": getattr(request.state, "audit_set", ""),
                    "query_text": getattr(request.state, "audit_query", ""),
                    "params": json.dumps(dict(request.query_params)),
                    "rows_returned": getattr(request.state, "audit_rows", 0), "bytes_sent": 0,
                    "duration_ms": int((time.monotonic() - start) * 1000),
                    "status": status, "error_class": error_class,
                    "source_ip": client_ip(request, cfg),
                })

    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "clickhouse": {
                "data": {"reachable": bool(ch) and ch.ping(),
                         "target": ch.describe_target() if ch else None},
                "audit": {"reachable": bool(audit_ch) and audit_ch.ping(),
                          "target": audit_ch.describe_target() if audit_ch else None},
            },
            "audit_buffer": audit.stats() if audit else None,
            "registry_clients": registry.count() if registry else 0,
            "tenant_id": settings.tenant_id if settings else None,
            "tenant_problem": settings.tenant_problem if settings else "no settings",
            "odata": {
                **(catalog.health() if catalog else
                   {"entity_sets": 0, "last_catalog_refresh": None, "skipped": []}),
                "page_size_ok": page_size_ok(ch, registry),
            },
        }

    from auth import can_see, get_client
    from edm import metadata_xml, service_document

    def visible_sets(ctx):
        """The sets this client may see, in name order (spec "Scopes")."""
        model = catalog.model(ctx.tenant_db) if catalog else None
        if model is None:
            raise ODataError(503, "unavailable",
                             "the catalogue has not loaded yet; try again in a minute")
        return [s for _, s in sorted(model.sets.items()) if can_see(ctx, s.name, s.group)]

    @app.get(SERVICE_PATH)
    @app.get(SERVICE_PATH + "/")
    def service_doc(request: Request, ctx=Depends(get_client)):
        return JSONResponse(service_document(service_root(request, cfg), visible_sets(ctx)),
                            headers={"Content-Type": "application/json;odata.metadata=minimal"})

    @app.get(SERVICE_PATH + "/$metadata")
    def metadata(ctx=Depends(get_client)):
        return Response(metadata_xml(visible_sets(ctx)), media_type="application/xml")

    from read import count_set, read_set
    from tokens import TokenSigner
    if not cfg.token_secret:
        logger.warning("ODATA_TOKEN_SECRET is not set: $skiptoken values will not survive a restart")
    app.state.signer = TokenSigner(cfg.token_secret)

    @app.api_route(SERVICE_PATH + "/$batch", methods=["GET", "POST"])
    def batch():
        raise ODataError(501, "not_implemented", "$batch is not supported by this service")

    @app.get(SERVICE_PATH + "/{segment}")
    def entity_set(segment: str, request: Request, ctx=Depends(get_client)):
        return read_set(request, segment, ctx)

    @app.get(SERVICE_PATH + "/{segment}/$count")
    def entity_count(segment: str, request: Request, ctx=Depends(get_client)):
        return count_set(request, segment, ctx)

    return app


def run() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    cfg = Config()
    from audit import AuditBuffer
    from catalog import ReportingCatalog
    from chclient import ChClient
    from registry import ClientRegistry
    from settings import Settings

    data_ch = ChClient(cfg, "for-odata", env_fallback=False)
    audit_ch = ChClient(cfg, "for-query", env_fallback=True)
    audit_ch.resolve()
    registry = ClientRegistry(cfg)
    settings = Settings(cfg, data_ch)
    audit = AuditBuffer(cfg, audit_ch)
    catalog = ReportingCatalog(cfg, data_ch, settings, registry)
    registry.start()
    settings.start()
    audit.start()
    catalog.start()
    from check import start_nightly
    start_nightly(cfg, catalog, settings)

    app = create_app(cfg, registry=registry, settings=settings, catalog=catalog, ch=data_ch,
                     audit_ch=audit_ch, audit=audit)

    import uvicorn
    uvicorn.run(app, host=cfg.api_host, port=cfg.api_port, proxy_headers=False)


if __name__ == "__main__":
    run()
