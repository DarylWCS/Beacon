"""The parameter vocabulary. A parameter row must use one of these keys.

`kind` decides how the value is written and read:

* `time`    -- a clock time "HH:MM"; value_num is minutes after midnight;
* `minutes` -- a whole number of minutes;
* `count`   -- a whole number (pallets, lines);
* `percent` -- a number, 2.5 meaning 2.5%.

`carrier` marks the keys that may be set per carrier as well as per facility.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class ParameterKey:
    key: str
    label: str
    kind: str
    unit: str
    description: str
    carrier: bool = False


KEYS: dict[str, ParameterKey] = {k.key: k for k in [
    ParameterKey("shift_start", "Shift start", "time", "time",
                 "When the day's picking shift starts, local time."),
    ParameterKey("shift_end", "Shift end", "time", "time",
                 "When the day's picking shift ends, local time. Time left and the rate "
                 "needed to finish the plan count to this."),
    ParameterKey("arrival_tolerance_min", "Arrival tolerance", "minutes", "min",
                 "A truck is on time when it arrives within this many minutes either side "
                 "of its booking (M-069)."),
    ParameterKey("receipt_turnaround_target_min", "Receipt turnaround target", "minutes", "min",
                 "A receipt is turned around on time when its last pallet is put away within "
                 "this many minutes of the truck arriving (FRD C-003, M-070)."),
    ParameterKey("carrier_cutoff", "Carrier cut-off", "time", "time",
                 "The latest time a carrier's loads may leave. Set per carrier.", carrier=True),
    ParameterKey("putaway_backlog_amber", "Putaway backlog, amber", "count", "pallets",
                 "Pallets waiting for putaway at which the backlog is amber."),
    ParameterKey("putaway_backlog_red", "Putaway backlog, red", "count", "pallets",
                 "Pallets waiting for putaway at which the backlog is red."),
    ParameterKey("putaway_age_amber_min", "Putaway wait, amber", "minutes", "min",
                 "A pallet waiting this long for putaway is amber."),
    ParameterKey("putaway_age_red_min", "Putaway wait, red", "minutes", "min",
                 "A pallet waiting this long for putaway is red."),
    ParameterKey("receipt_variance_amber_pct", "Receipt variance, amber", "percent", "%",
                 "A receipt more than this far over or short of expected is amber."),
    ParameterKey("receipt_variance_red_pct", "Receipt variance, red", "percent", "%",
                 "A receipt more than this far over or short of expected is red."),
]}

_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class ParameterValueError(ValueError):
    pass


def normalise(key: str, value: str) -> tuple[str, float]:
    """(the value as stored, its number). Raises ParameterValueError."""
    spec = KEYS.get(key)
    if spec is None:
        raise ParameterValueError(f"unknown parameter {key!r}; known: {', '.join(sorted(KEYS))}")
    text = (value or "").strip()
    if spec.kind == "time":
        m = _TIME.match(text)
        if not m:
            raise ParameterValueError(f"{spec.label} is a time, HH:MM (e.g. 06:00); got {value!r}")
        h, mi = int(m.group(1)), int(m.group(2))
        return f"{h:02d}:{mi:02d}", float(h * 60 + mi)
    try:
        num = float(text)
    except ValueError:
        raise ParameterValueError(f"{spec.label} is a number; got {value!r}") from None
    if num < 0:
        raise ParameterValueError(f"{spec.label} cannot be negative")
    if spec.kind in ("minutes", "count"):
        if not num.is_integer():
            raise ParameterValueError(f"{spec.label} is a whole number; got {value!r}")
        return str(int(num)), num
    return f"{num:g}", num
