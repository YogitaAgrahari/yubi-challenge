"""Small, dependency-free calendar-arithmetic helpers."""
from __future__ import annotations

import calendar as _cal
from datetime import date


def days_in_month(year: int, month: int) -> int:
    return _cal.monthrange(year, month)[1]


def is_leap(year: int) -> bool:
    return _cal.isleap(year)


def is_last_day_of_month(d: date) -> bool:
    return d.day == days_in_month(d.year, d.month)


def is_last_day_of_feb(d: date) -> bool:
    return d.month == 2 and is_last_day_of_month(d)


def add_months(d: date, months: int, anchor_day: int | None = None, eom: bool = False) -> date:
    """Shift ``d`` by ``months`` calendar months.

    The day-of-month is ``anchor_day`` (default: ``d.day``) clipped to the length of the
    target month, or the last day of the target month when ``eom`` is set.  Passing the
    *original* anchor (rather than chaining shifts) avoids cumulative drift
    (31 Aug -> 28 Feb -> 28 Aug would be wrong; 31 Aug -> 28 Feb, 31 Aug is right).
    """
    total = d.year * 12 + (d.month - 1) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    dim = days_in_month(year, month)
    day = dim if eom else min(anchor_day if anchor_day is not None else d.day, dim)
    return date(year, month, day)
