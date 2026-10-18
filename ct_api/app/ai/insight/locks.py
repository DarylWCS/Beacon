"""One run per card at a time, and at most two per tenant.

In-process: ct-api runs one worker (docker-compose), so an asyncio lock is the whole
answer and needs no database round trip. A second worker would need these to become
Postgres advisory locks (`pg_try_advisory_lock(hashtext('insight:' || card_id))`) and
a shared counter; the interface stays the same.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

CARD_WAIT_S = 10
PER_TENANT = 2

_card_locks: dict[str, asyncio.Lock] = {}
_tenant_gates: dict[int, asyncio.Semaphore] = {}


class Busy(Exception):
    """Another run of the same card is still going after CARD_WAIT_S."""


@asynccontextmanager
async def card_lock(card_id: str, wait_s: float = CARD_WAIT_S):
    lock = _card_locks.setdefault(card_id, asyncio.Lock())
    try:
        await asyncio.wait_for(lock.acquire(), wait_s)
    except asyncio.TimeoutError:
        raise Busy(card_id) from None
    try:
        yield
    finally:
        lock.release()


@asynccontextmanager
async def tenant_slot(tenant_id: int):
    """Queues behind the tenant's other runs; a board of six cards opens in waves."""
    gate = _tenant_gates.setdefault(tenant_id, asyncio.Semaphore(PER_TENANT))
    async with gate:
        yield


def is_running(card_id: str) -> bool:
    lock = _card_locks.get(card_id)
    return bool(lock and lock.locked())
