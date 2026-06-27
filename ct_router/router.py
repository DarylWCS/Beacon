"""Pure routing decision: given a parsed event, choose its target stream.

No I/O. The service loop handles JSON parsing (passing None on failure) and the
actual XADD/XACK against Redis.
"""

import re

_VALID_EVENT_TYPE = re.compile(r"^[a-z0-9_]+$")


class RouteDecision:
    """Where a message should go. reason is None when routed to a typed stream;
    a non-None reason means it goes to the DLQ and explains why."""

    def __init__(self, stream: str, reason: str | None = None):
        self.stream = stream
        self.reason = reason


def decide_route(event: dict | None, prefix: str, dlq: str) -> RouteDecision:
    if event is None:
        return RouteDecision(dlq, "invalid_json")
    if not isinstance(event, dict):
        return RouteDecision(dlq, "not_a_json_object")
    event_type = event.get("event_type")
    if not isinstance(event_type, str):
        return RouteDecision(dlq, "missing_event_type")
    if not _VALID_EVENT_TYPE.match(event_type):
        return RouteDecision(dlq, "invalid_event_type")
    return RouteDecision(prefix + event_type, None)
