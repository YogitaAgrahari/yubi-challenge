"""Coupon-schedule generation (backward from maturity, with short/long first stubs)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache

from .businessdays import WEEKENDS, BusinessDayConvention, Calendar
from .dates import add_months, is_last_day_of_month


@dataclass(frozen=True)
class Period:
    """One accrual period.

    ``start``/``end`` are the real (unadjusted) accrual dates.  ``ref_start``/``ref_end`` is
    the *notional regular period* the stub is measured against; for regular periods they are
    identical to ``start``/``end``.  ``pay_date`` is ``end`` rolled by the business-day rule.
    """

    start: date
    end: date
    ref_start: date
    ref_end: date
    pay_date: date

    @property
    def is_stub(self) -> bool:
        return self.start != self.ref_start


# Schedules depend only on the term sheet, and a book holds many positions in the same bond, so
# they are memoised by term-sheet key (every argument is hashable: dates, ints, enums, a frozen
# Calendar).  The result is a tuple of frozen Periods, so sharing it is safe.  Bounded: a 30y
# monthly schedule is 360 periods, so 4,096 term sheets cap the cache at tens of MB.
# build_schedule.__wrapped__ is the uncached builder; build_schedule.cache_info() reports hits.
SCHEDULE_CACHE_SIZE = 4096


@lru_cache(maxsize=SCHEDULE_CACHE_SIZE)
def build_schedule(issue: date, maturity: date, freq: int, *, eom: bool = False,
                   long_first_stub: bool = False, calendar: Calendar = WEEKENDS,
                   bdc: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
                   ) -> tuple[Period, ...]:
    """Build the periods of a bond, generating coupon dates *backwards from maturity*.

    Each date is ``maturity - k*months`` computed from the maturity anchor (no drift).
    If the issue date does not fall on the grid the first period is a short stub, or a long
    stub when ``long_first_stub`` is set.
    """
    if freq <= 0 or 12 % freq:
        raise ValueError("freq must divide 12 (1, 2, 3, 4, 6, 12)")
    if maturity <= issue:
        raise ValueError("maturity must be after issue")
    if eom and not is_last_day_of_month(maturity):
        raise ValueError("eom=True requires maturity on the last day of a month")
    months = 12 // freq
    anchor = maturity.day

    ends = [maturity]
    k = 1
    while True:
        d = add_months(maturity, -k * months, anchor, eom)
        if d <= issue:
            break
        ends.append(d)
        k += 1
    ends.reverse()
    notional_start = d  # last grid date on/before issue

    if long_first_stub and notional_start < issue and len(ends) > 1:
        notional_start = ends[0]  # merge the first regular period into the stub
        ends = ends[1:]

    starts = [issue] + ends[:-1]
    refs = [notional_start] + ends[:-1]
    return tuple(Period(s, e, r, e, calendar.adjust(e, bdc)) for s, e, r in zip(starts, ends, refs))
