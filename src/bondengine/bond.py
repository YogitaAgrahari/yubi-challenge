"""Bond term-sheet description."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cached_property

from .businessdays import WEEKENDS, BusinessDayConvention, Calendar
from .daycount import DayCount
from .schedule import Period, build_schedule


def to_decimal(x) -> Decimal:
    """Exact conversion: floats go through ``str`` so 0.0575 means 0.0575, not 0.05749999..."""
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


@dataclass(frozen=True)
class Bond:
    """A fixed-rate bullet bond quoted per 100 face.

    ``coupon`` is the annual rate as a fraction (0.0575 == 5.75%).  A zero coupon is a
    zero-coupon bond; no special case is needed in the pricer.
    """

    issue: date
    maturity: date
    coupon: Decimal
    freq: int = 2
    day_count: DayCount = DayCount.THIRTY_360_US
    redemption: Decimal = Decimal(100)
    eom: bool = False
    long_first_stub: bool = False
    calendar: Calendar = WEEKENDS
    bdc: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
    id: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "coupon", to_decimal(self.coupon))
        object.__setattr__(self, "redemption", to_decimal(self.redemption))
        if self.coupon < 0:
            raise ValueError("coupon must be >= 0")
        if self.redemption <= 0:
            raise ValueError("redemption must be > 0")
        self.periods  # validate the schedule eagerly (fails fast on bad terms)

    @cached_property
    def periods(self) -> tuple[Period, ...]:
        return build_schedule(self.issue, self.maturity, self.freq, eom=self.eom,
                              long_first_stub=self.long_first_stub,
                              calendar=self.calendar, bdc=self.bdc)

    @property
    def regular_coupon(self) -> Decimal:
        """Cash coupon of one regular period per 100 face."""
        return Decimal(100) * self.coupon / self.freq
