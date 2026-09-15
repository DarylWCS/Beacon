"""Offset encode/decode and the Redis-backed store against a dict-backed fake."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from offsets import RedisOffsetStore, decode, encode  # noqa: E402


class _FakeRedis:
    def __init__(self):
        self.h: dict[str, dict[str, str]] = {}

    def hget(self, key, field):
        return self.h.get(key, {}).get(field)

    def hset(self, key, field, value):
        self.h.setdefault(key, {})[field] = value


def test_round_trip_ten_byte_values():
    c = bytes(range(10))
    i = bytes(range(10, 20))
    assert decode(encode(c, i)) == (c, i)


def test_encode_is_hex_pair():
    assert encode(b"\x00\x01", b"\xff") == "0001:ff"


def test_decode_rejects_missing_separator():
    with pytest.raises(ValueError):
        decode("deadbeef")


def test_store_get_none_when_absent():
    store = RedisOffsetStore(_FakeRedis(), "ct.cdc.offsets")
    assert store.get("CSNX_CDC", "CD_TASK") is None


def test_store_set_then_get():
    r = _FakeRedis()
    store = RedisOffsetStore(r, "ct.cdc.offsets")
    store.set("CSNX_CDC", "CD_TASK", b"\x00" * 9 + b"\x05", b"\x00" * 9 + b"\x06")
    assert store.get("CSNX_CDC", "CD_TASK") == (b"\x00" * 9 + b"\x05", b"\x00" * 9 + b"\x06")
    assert r.h["ct.cdc.offsets"]["CSNX_CDC.CD_TASK"] == "00000000000000000005:00000000000000000006"
