"""Order events by timestamp and compute per-event pacing delays.

Pure: returns the delay schedule; main.py does the actual sleeping.
"""

VALID_MODES = ("bulk", "paced")


def order_events(events: list[dict]) -> list[dict]:
    return sorted(events, key=lambda e: e["timestamp"])


def compute_delays(events: list[dict], mode: str, speed: float) -> list[float]:
    """Per-event seconds to sleep before emitting. Input MUST be pre-sorted by
    timestamp ascending (call order_events first); negative gaps are clamped to 0."""
    if mode not in VALID_MODES:
        raise ValueError(f"unknown mode '{mode}' (expected one of {VALID_MODES})")
    if speed <= 0:
        raise ValueError("speed must be > 0")
    if not events:
        return []
    if mode == "bulk":
        return [0.0] * len(events)
    delays = [0.0]
    for prev, cur in zip(events, events[1:]):
        gap = (cur["timestamp"] - prev["timestamp"]).total_seconds() / speed
        delays.append(gap if gap > 0 else 0.0)
    return delays
