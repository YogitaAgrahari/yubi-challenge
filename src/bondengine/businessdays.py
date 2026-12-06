"""Business-day calendars and roll conventions."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum
from pathlib import Path


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "Unadjusted"
    FOLLOWING = "Following"
    MODIFIED_FOLLOWING = "ModifiedFollowing"
    PRECEDING = "Preceding"
    MODIFIED_PRECEDING = "ModifiedPreceding"

    @classmethod
    def parse(cls, text: str) -> "BusinessDayConvention":
        key = text.strip().lower().replace(" ", "").replace("_", "")
        for member in cls:
            if member.value.lower() == key:
                return member
        raise ValueError(f"unknown business-day convention {text!r}")


@dataclass(frozen=True)
class Calendar:
    """Weekend set + explicit holiday set.  Holidays are *injected*, never guessed."""

    name: str = "WEEKENDS"
    holidays: frozenset = frozenset()
    weekend: frozenset = frozenset({5, 6})  # Saturday, Sunday

    @classmethod
    def from_csv(cls, path, name: str | None = None) -> "Calendar":
        """Load holidays from a CSV with an ISO ``date`` column (e.g. an exchange's published list)."""
        with open(path, newline="", encoding="utf-8") as fh:
            days = frozenset(date.fromisoformat(r["date"].strip())
                             for r in csv.DictReader(fh) if (r.get("date") or "").strip())
        if not days:
            raise ValueError(f"no holidays found in {path}")
        return cls(name=name or Path(path).stem, holidays=days)

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def _roll(self, d: date, step: int) -> date:
        for _ in range(366):
            if self.is_business_day(d):
                return d
            d += timedelta(days=step)
        raise ValueError(f"calendar {self.name!r} has no business day within a year of {d}")

    def adjust(self, d: date, bdc: BusinessDayConvention) -> date:
        if bdc is BusinessDayConvention.UNADJUSTED:
            return d
        if bdc is BusinessDayConvention.FOLLOWING:
            return self._roll(d, +1)
        if bdc is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if bdc is BusinessDayConvention.MODIFIED_FOLLOWING:
            r = self._roll(d, +1)
            return r if r.month == d.month else self._roll(d, -1)
        if bdc is BusinessDayConvention.MODIFIED_PRECEDING:
            r = self._roll(d, -1)
            return r if r.month == d.month else self._roll(d, +1)
        raise AssertionError(bdc)


WEEKENDS = Calendar()
