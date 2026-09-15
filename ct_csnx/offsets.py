"""Persisted per-CD-table poll offsets.

An offset is the (IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ) pair of the last row the
poller has fully published. It is written *after* the batch's XADDs succeed, so a
crash in between re-polls the same rows (at-least-once; every downstream sink is
idempotent). The poller only ever stores an offset that ends a complete commit.

Redis is the store because it is already a hard dependency running with AOF on and
it holds the very streams the offsets describe. The protocol is two methods so a
Postgres-backed store is a drop-in if durability requirements change.
"""

from typing import Protocol


class OffsetStore(Protocol):
    def get(self, cd_schema: str, cd_table: str) -> tuple[bytes, bytes] | None: ...
    def set(self, cd_schema: str, cd_table: str, commitseq: bytes, intentseq: bytes) -> None: ...


def encode(commitseq: bytes, intentseq: bytes) -> str:
    return f"{commitseq.hex()}:{intentseq.hex()}"


def decode(value: str) -> tuple[bytes, bytes]:
    commit_hex, _, intent_hex = value.partition(":")
    if not commit_hex or not intent_hex:
        raise ValueError(f"malformed offset {value!r}; expected '<commitseq_hex>:<intentseq_hex>'")
    return bytes.fromhex(commit_hex), bytes.fromhex(intent_hex)


def field_name(cd_schema: str, cd_table: str) -> str:
    return f"{cd_schema}.{cd_table}"


class RedisOffsetStore:
    """Hash `<key>`; field `<CD_SCHEMA>.<CD_TABLE>`; value `<commitseq_hex>:<intentseq_hex>`."""

    def __init__(self, redis_client, key: str):
        self._r = redis_client
        self._key = key

    def get(self, cd_schema: str, cd_table: str) -> tuple[bytes, bytes] | None:
        value = self._r.hget(self._key, field_name(cd_schema, cd_table))
        if not value:
            return None
        return decode(value)

    def set(self, cd_schema: str, cd_table: str, commitseq: bytes, intentseq: bytes) -> None:
        self._r.hset(self._key, field_name(cd_schema, cd_table), encode(commitseq, intentseq))
