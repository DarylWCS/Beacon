"""API-key authentication and per-client scope/rate enforcement.

Auth is a chain with one link today (API key). A phase-2 Entra JWT link adds
a second way to produce ClientContext; nothing downstream changes.
"""

import hashlib
import threading
import time
from dataclasses import dataclass

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class ClientContext:
    client_id: str
    name: str
    scopes: list[str]
    rate_limit_per_min: int
    max_result_rows: int


class RateLimiter:
    """Fixed-window per-minute counter. Single-instance service, so in-process
    state is authoritative."""

    def __init__(self):
        self._counts: dict[tuple[str, int], int] = {}
        self._lock = threading.Lock()

    def allow(self, client_id: str, limit_per_min: int, now: float | None = None) -> bool:
        with self._lock:
            minute = int((now if now is not None else time.time()) // 60)
            # drop stale windows so the dict can't grow unbounded
            for k in [k for k in self._counts if k[1] < minute - 1]:
                self._counts.pop(k, None)
            key = (client_id, minute)
            n = self._counts.get(key, 0) + 1
            self._counts[key] = n
            return n <= limit_per_min


def get_client(request: Request) -> ClientContext:
    key = request.headers.get("X-API-Key")
    if not key:
        raise HTTPException(401, "missing X-API-Key header")
    registry = request.app.state.registry
    row = registry.lookup(hashlib.sha256(key.encode()).hexdigest()) if registry else None
    if row is None:
        raise HTTPException(401, "unknown or revoked API key")
    ctx = ClientContext(client_id=row["id"], name=row["name"], scopes=row["scopes"],
                        rate_limit_per_min=row["rate_limit_per_min"],
                        max_result_rows=row["max_result_rows"])
    # stash for the audit middleware (Task 13) before checking rate limits
    request.state.client = ctx
    limiter = getattr(request.app.state, "limiter", None)
    if limiter is not None and not limiter.allow(ctx.client_id, ctx.rate_limit_per_min):
        raise HTTPException(429, "rate limit exceeded")
    return ctx


def has_dataset_scope(ctx: ClientContext, name: str) -> bool:
    return "dataset:*" in ctx.scopes or f"dataset:{name}" in ctx.scopes


def require_dataset(ctx: ClientContext, name: str) -> None:
    if not has_dataset_scope(ctx, name):
        raise HTTPException(403, f"client {ctx.name!r} lacks scope dataset:{name}")


def require_sql(ctx: ClientContext) -> None:
    if "sql" not in ctx.scopes:
        raise HTTPException(403, f"client {ctx.name!r} lacks scope sql")


def allowed_datasets(ctx: ClientContext, all_names: list[str]) -> list[str]:
    return [n for n in all_names if has_dataset_scope(ctx, n)]
