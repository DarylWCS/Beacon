"""Serialize events and publish them to a Redis stream as `data=<json>`.

Matches ct_csnx/service.py: XADD <stream> * data <json-string>.
"""
import json

from timeshift import iso_z


def serialize_event(event: dict) -> dict:
    out = dict(event)
    out["timestamp"] = iso_z(event["timestamp"])
    return out


class Emitter:
    def __init__(self, client, stream: str, dry_run: bool = False):
        self._client = client
        self._stream = stream
        self._dry_run = dry_run
        self.count = 0

    def emit(self, event: dict) -> None:
        payload = json.dumps(serialize_event(event))
        if not self._dry_run:
            self._client.xadd(self._stream, {"data": payload})
        self.count += 1
