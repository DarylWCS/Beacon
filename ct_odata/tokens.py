"""Signed $skiptoken values for keyset paging.

A token carries the ordering values of the last row served (as ClickHouse's own
toString of each column, so CAST(value AS <type>) restores them exactly) and the rows
still owed to a $top. It is bound to the set and the query options that produced it
(HMAC-SHA256 over both), so a client can neither forge one nor replay it on another query.
"""

import base64
import hashlib
import hmac
import json
import secrets


class BadToken(ValueError):
    pass


class TokenSigner:
    def __init__(self, secret: str = ""):
        self._key = (secret or secrets.token_hex(32)).encode()

    def _mac(self, body: bytes, bound_to: str) -> bytes:
        return hmac.new(self._key, body + b"\x00" + bound_to.encode(), hashlib.sha256).digest()

    def sign(self, values: list[str | None], remaining: int | None, bound_to: str) -> str:
        body = json.dumps({"v": values, "r": remaining}, separators=(",", ":")).encode()
        raw = self._mac(body, bound_to) + body
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def verify(self, token: str, bound_to: str) -> tuple[list[str | None], int | None]:
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        except (ValueError, TypeError):
            raise BadToken("the $skiptoken is not valid")
        mac, body = raw[:32], raw[32:]
        if len(mac) != 32 or not hmac.compare_digest(mac, self._mac(body, bound_to)):
            raise BadToken("the $skiptoken does not belong to this query")
        try:
            data = json.loads(body)
            return list(data["v"]), data["r"]
        except (ValueError, KeyError, TypeError):
            raise BadToken("the $skiptoken is not valid")
