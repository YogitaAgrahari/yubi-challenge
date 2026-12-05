"""Day-count conventions.  Every year fraction is an exact ``Decimal`` (no floats)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from .dates import is_last_day_of_feb, is_leap

ZERO = Decimal(0)


class DayCount(str, Enum):
    THIRTY_360_US = "30/360US"
    THIRTY_E_360 = "30E/360"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"

    @classmethod
    def parse(cls, text: str) -> "DayCount":
        key = text.strip().upper().replace(" ", "")
        try:
            return _ALIASES[key]
        except KeyError:
            if key in ("ACT/ACT", "ACTUAL/ACTUAL"):
                raise ValueError("'ACT/ACT' is ambiguous: say 'ACT/ACT ISDA' or 'ACT/ACT ICMA'") from None
            raise ValueError(f"unknown day-count convention {text!r}") from None


_ALIASES = {
    "30/360": DayCount.THIRTY_360_US, "30/360US": DayCount.THIRTY_360_US,
    "30U/360": DayCount.THIRTY_360_US, "BONDBASIS": DayCount.THIRTY_360_US,
    "30E/360": DayCount.THIRTY_E_360, "EUROBOND": DayCount.THIRTY_E_360,
    "ACT/360": DayCount.ACT_360, "ACTUAL/360": DayCount.ACT_360,
    "ACT/365": DayCount.ACT_365F, "ACT/365F": DayCount.ACT_365F,
    "ACT/365FIXED": DayCount.ACT_365F, "ACTUAL/365F": DayCount.ACT_365F,
    "ACT/ACTISDA": DayCount.ACT_ACT_ISDA, "ACTUAL/ACTUALISDA": DayCount.ACT_ACT_ISDA,
    "ACT/ACTICMA": DayCount.ACT_ACT_ICMA, "ACT/ACTISMA": DayCount.ACT_ACT_ICMA,
    "ACTUAL/ACTUALICMA": DayCount.ACT_ACT_ICMA,
}


def _days_30_360_us(d1: date, d2: date) -> int:
    """30/360 US (NASD / Bond Basis) including the end-of-February rules."""
    dd1, dd2 = d1.day, d2.day
    if is_last_day_of_feb(d1) and is_last_day_of_feb(d2):
        dd2 = 30
    if is_last_day_of_feb(d1):
        dd1 = 30
    if dd2 == 31 and dd1 >= 30:
        dd2 = 30
    if dd1 == 31:
        dd1 = 30
    return 360 * (d2.year - d1.year) + 30 * (d2.month - d1.month) + (dd2 - dd1)


def _days_30e_360(d1: date, d2: date) -> int:
    """30E/360 (Eurobond basis): day 31 -> 30 on both ends."""
    return (360 * (d2.year - d1.year) + 30 * (d2.month - d1.month)
            + (min(d2.day, 30) - min(d1.day, 30)))


def days_between(conv: DayCount, d1: date, d2: date) -> int:
    """Number of days between two dates *as counted by the convention*."""
    if conv is DayCount.THIRTY_360_US:
        return _days_30_360_us(d1, d2)
    if conv is DayCount.THIRTY_E_360:
        return _days_30e_360(d1, d2)
    return (d2 - d1).days


def _year_len(year: int) -> int:
    return 366 if is_leap(year) else 365


def year_fraction(conv: DayCount, d1: date, d2: date, *, ref_start: date | None = None,
                  ref_end: date | None = None, freq: int | None = None) -> Decimal:
    """Year fraction from ``d1`` to ``d2``.

    ``ACT/ACT ICMA`` needs the enclosing reference (coupon) period and frequency.
    """
    if d1 == d2:
        return ZERO
    if d2 < d1:
        return -year_fraction(conv, d2, d1, ref_start=ref_start, ref_end=ref_end, freq=freq)
    if conv in (DayCount.THIRTY_360_US, DayCount.THIRTY_E_360):
        return Decimal(days_between(conv, d1, d2)) / 360
    if conv is DayCount.ACT_360:
        return Decimal((d2 - d1).days) / 360
    if conv is DayCount.ACT_365F:
        return Decimal((d2 - d1).days) / 365
    if conv is DayCount.ACT_ACT_ISDA:
        y1, y2 = d1.year, d2.year
        if y1 == y2:
            return Decimal((d2 - d1).days) / _year_len(y1)
        first = Decimal((date(y1 + 1, 1, 1) - d1).days) / _year_len(y1)
        last = Decimal((d2 - date(y2, 1, 1)).days) / _year_len(y2)
        return first + (y2 - y1 - 1) + last
    if conv is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not freq:
            raise ValueError("ACT/ACT ICMA needs ref_start, ref_end and freq")
        return Decimal((d2 - d1).days) / (freq * Decimal((ref_end - ref_start).days))
    raise AssertionError(conv)
