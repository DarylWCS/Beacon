"""$filter -> ClickHouse WHERE with bind parameters, and the date-window rule.

Placeholder until Task 7 of the plan: every $filter is refused with 501.
"""

from dataclasses import dataclass

from errors import ODataError


@dataclass
class Compiled:
    sql: str
    params: dict
    window_days: float | None      # span on the set's date column, None when not bounded


def compile_filter(es, text: str, *, wallclock: bool = True) -> Compiled:
    raise ODataError(501, "not_implemented", "$filter is not supported yet")
