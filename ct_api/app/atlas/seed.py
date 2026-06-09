"""Source of truth for Atlas Ops seed data, ported from the design prototype's
data.jsx. Card payloads, the library, alerts, and initial boards live here so
both the library-add path and the assistant produce identical cards."""
from __future__ import annotations

import copy
import math

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def series_from(seed: int, n: int, base: float, amp: float, trend: float) -> list[int]:
    """Deterministic pseudo-random series. JS Math.round == floor(x + 0.5)."""
    s = seed
    out: list[int] = []
    for i in range(n):
        s = (s * 9301 + 49297) % 233280
        r = s / 233280
        out.append(max(0, math.floor(base + trend * i + (r - 0.5) * amp + 0.5)))
    return out


# yfmt format tokens (the frontend maps these to formatter fns):
#   "usdK"   -> f"${v}K"
#   "divK1"  -> f"{v/1000:.1f}K"
#   "plainK" -> f"{v}K"
