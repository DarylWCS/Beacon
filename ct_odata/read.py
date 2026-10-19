"""GET /odata/v1/{set} and /{set}/$count: rows of one entity set, a page at a time."""

import logging
import re
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse

from auth import ClientContext, require
from chclient import ChUnavailable
from errors import ODataError
from odata_filter import compile_filter
from query import Options, build_count, build_select, json_value, parse_options
from tokens import BadToken
from urls import service_root

logger = logging.getLogger(__name__)

_MAXPAGESIZE = re.compile(r"odata\.maxpagesize\s*=\s*(\d+)", re.IGNORECASE)


def _entity_set(request: Request, segment: str, ctx: ClientContext):
    app = request.app.state
    if "(" in segment:
        raise ODataError(501, "not_implemented", "reading a single entity by key is not supported")
    problem = app.settings.tenant_problem if app.settings else "no settings"
    if problem:
        raise ODataError(503, "tenant_unset", f"this service is serving no data: {problem}")
    model = app.catalog.model(ctx.tenant_db) if app.catalog else None
    if model is None:
        raise ODataError(503, "unavailable", "the catalogue has not loaded yet; try again in a minute")
    es = model.sets.get(segment)
    if es is None:
        raise ODataError(404, "unknown_set", f"there is no entity set {segment!r}")
    require(ctx, es.name, es.group)
    request.state.audit_set = es.name
    return es, model.db


def _filter_and_window(request: Request, es, opts: Options, ctx: ClientContext, *, counting: bool):
    """Compile $filter; on a fact or detail set enforce the date window (spec D8)."""
    compiled = None
    if opts.filter:
        settings = request.app.state.settings
        compiled = compile_filter(es, opts.filter, wallclock=es.group == "measures",
                                  tenant_tz=settings.tenant_tz if settings else "UTC")
    if es.windowed and (counting or not opts.is_preview):
        if compiled is None or compiled.window_days is None:
            raise ODataError(400, "window_required",
                             f"{es.name} needs a $filter on {es.date_column} with a lower and an upper "
                             f"bound (ge/gt and le/lt, or eq), at most {ctx.max_window_days} days apart")
        if compiled.window_days > ctx.max_window_days:
            raise ODataError(400, "window_too_wide",
                             f"the $filter on {es.date_column} spans {compiled.window_days:g} days; "
                             f"this client may read at most {ctx.max_window_days}")
    return compiled


def _run(ch, sql, params):
    try:
        return ch.query(sql, params)
    except ChUnavailable as e:
        raise ODataError(503, "unavailable", str(e))
    except ODataError:
        raise
    except Exception as e:
        logger.warning("query failed: %s", sql, exc_info=True)
        first = str(e).splitlines()[0][:300] if str(e) else ""
        raise ODataError(504, "query_failed", f"the query failed: {e.__class__.__name__} {first}".strip())


def read_set(request: Request, segment: str, ctx: ClientContext):
    app = request.app.state
    es, db = _entity_set(request, segment, ctx)
    opts = parse_options(request.query_params.multi_items(), request.headers.get("accept", ""))
    compiled = _filter_and_window(request, es, opts, ctx, counting=False)

    page = ctx.odata_page_size
    prefer = _MAXPAGESIZE.search(request.headers.get("prefer", ""))
    if prefer:
        page = max(1, min(page, int(prefer.group(1))))

    bound_to = f"{es.name}|{ctx.client_id}|{opts.canonical()}"
    after, remaining = None, opts.top
    if opts.skiptoken:
        try:
            after, remaining = app.signer.verify(opts.skiptoken, bound_to)
        except BadToken as e:
            raise ODataError(400, "bad_token", str(e))
    want = page if remaining is None else min(page, remaining)

    rows, plan = [], None
    if want > 0:
        plan = build_select(es, opts, db=db, tenant=app.settings.tenant_id, page=page,
                            filter_sql=compiled.sql if compiled else "",
                            filter_params=compiled.params if compiled else None,
                            after=after, rows=want)
        request.state.audit_query = plan.sql
        rows = _run(app.ch, plan.sql, plan.params).result_rows
    more = len(rows) > want
    rows = rows[:want]

    out_cols = plan.out_cols if plan else (opts.select or [p.name for p in es.props])
    props = [es.prop(c) for c in out_cols]
    values = [{p.name: json_value(r[i], p.edm, opts.ieee754) for i, p in enumerate(props)}
              for r in rows]
    request.state.audit_rows = len(values)

    root = service_root(request, app.cfg)
    body = {"@odata.context": f"{root}/$metadata#{es.name}"
            + (f"({','.join(opts.select)})" if opts.select else "")}
    if opts.count and not opts.skiptoken:
        sql, params = build_count(es, db=db, tenant=app.settings.tenant_id,
                                  filter_sql=compiled.sql if compiled else "",
                                  filter_params=compiled.params if compiled else None)
        body["@odata.count"] = int(_run(app.ch, sql, params).result_rows[0][0])
    body["value"] = values
    left = None if remaining is None else remaining - len(values)
    if more and (left is None or left > 0):
        token = app.signer.sign(list(rows[-1][len(out_cols):]), left, bound_to)
        query = [(k, v) for k, v in request.query_params.multi_items() if k != "$skiptoken"]
        body["@odata.nextLink"] = f"{root}/{es.name}?{urlencode(query + [('$skiptoken', token)])}"

    headers = {"Content-Type": "application/json;odata.metadata=minimal;IEEE754Compatible="
               + ("true" if opts.ieee754 else "false")}
    if prefer:
        headers["Preference-Applied"] = f"odata.maxpagesize={page}"
    return JSONResponse(body, headers=headers)


def count_set(request: Request, segment: str, ctx: ClientContext):
    app = request.app.state
    es, db = _entity_set(request, segment, ctx)
    opts = parse_options(request.query_params.multi_items())
    compiled = _filter_and_window(request, es, opts, ctx, counting=True)
    sql, params = build_count(es, db=db, tenant=app.settings.tenant_id,
                              filter_sql=compiled.sql if compiled else "",
                              filter_params=compiled.params if compiled else None)
    request.state.audit_query = sql
    n = int(_run(app.ch, sql, params).result_rows[0][0])
    request.state.audit_rows = 1
    return PlainTextResponse(str(n))
