"""Who is calling, and what they may see. Adapted from ct_query/auth.py.

Sign-in is HTTP Basic -- user name = the API client's name, password = its key -- which
Power BI's and Excel's OData connectors support with no set-up; X-API-Key also works.

Scopes (ct-api validates them; spec "Scopes"):
  odata:measures          kv_* and the kv__ support views
  odata:dimensions        odata_views rows of kind dimension (added with measures)
  odata:detail:<view>     one fact or detail view
  odata:detail:*          every fact and detail view
"""

import base64
import binascii
import hashlib
import threading
import time
from dataclasses import dataclass

from fastapi import Request

from errors import ODataError, unauthenticated


@dataclass(frozen=True)
class ClientContext:
    client_id: str
    name: str
    scopes: list[str]
    rate_limit_per_min: int
    odata_page_size: int
    max_window_days: int
    tenant_db: str
    auth_method: str


class RateLimiter:
    """Fixed-window per-minute counter. Single-instance service, so in-process
    state is authoritative. Separate from ct_query's: a client's limit applies to
    each service on its own (spec D17)."""

    def __init__(self):
        self._counts: dict[tuple[str, int], int] = {}
        self._lock = threading.Lock()

    def allow(self, client_id: str, limit_per_min: int, now: float | None = None) -> bool:
        with self._lock:
            minute = int((now if now is not None else time.time()) // 60)
            for k in [k for k in self._counts if k[1] < minute - 1]:
                self._counts.pop(k, None)
            key = (client_id, minute)
            n = self._counts.get(key, 0) + 1
            self._counts[key] = n
            return n <= limit_per_min


def _credentials(request: Request) -> tuple[str | None, str, str]:
    """(user name or None, key, auth method) from the request; raises 401 when absent."""
    header = request.headers.get("Authorization", "")
    if header[:6].lower() == "basic ":
        try:
            user, sep, key = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8").partition(":")
        except (binascii.Error, UnicodeDecodeError):
            raise unauthenticated("malformed Basic credentials")
        if not sep or not key:
            raise unauthenticated("Basic credentials need a user name and the API key as password")
        return user, key, "basic"
    key = request.headers.get("X-API-Key")
    if key:
        return None, key, "api_key"
    raise unauthenticated("sign in with Basic: user name = API client name, password = API key")


def get_client(request: Request) -> ClientContext:
    user, key, method = _credentials(request)
    registry = request.app.state.registry
    row = registry.lookup(hashlib.sha256(key.encode()).hexdigest()) if registry else None
    if row is None or (user is not None and user != row["name"]):
        raise unauthenticated("unknown user name or API key")
    ctx = ClientContext(client_id=row["id"], name=row["name"], scopes=list(row["scopes"]),
                        rate_limit_per_min=row["rate_limit_per_min"],
                        odata_page_size=row.get("odata_page_size", 10_000),
                        max_window_days=row.get("max_window_days", 92),
                        tenant_db=row.get("tenant_db", "ct_reporting"),
                        auth_method=method)
    # stash for the audit middleware before checking rate limits
    request.state.client = ctx
    limiter = getattr(request.app.state, "limiter", None)
    if limiter is not None and not limiter.allow(ctx.client_id, ctx.rate_limit_per_min):
        raise ODataError(429, "rate_limited",
                         f"more than {ctx.rate_limit_per_min} requests in a minute")
    return ctx


MEASURES = "measures"
DIMENSION = "dimension"
FACT = "fact"
DETAIL = "detail"


def scope_for(view: str, group: str) -> str:
    """The scope a set needs: the one named in a 403."""
    if group == MEASURES:
        return "odata:measures"
    if group == DIMENSION:
        return "odata:dimensions"
    return f"odata:detail:{view}"


def can_see(ctx: ClientContext, view: str, group: str) -> bool:
    s = ctx.scopes
    if group == MEASURES:
        return "odata:measures" in s
    if group == DIMENSION:
        # ct-api adds dimensions with measures; accept measures alone too, so an older row works
        return "odata:dimensions" in s or "odata:measures" in s
    if group in (FACT, DETAIL):
        return "odata:detail:*" in s or f"odata:detail:{view}" in s
    return False


def require(ctx: ClientContext, view: str, group: str) -> None:
    if not can_see(ctx, view, group):
        raise ODataError(403, "forbidden",
                         f"client {ctx.name!r} lacks scope {scope_for(view, group)}")
