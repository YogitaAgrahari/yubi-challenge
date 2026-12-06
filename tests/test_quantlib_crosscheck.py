"""Independent cross-check against QuantLib (pinned; the module is skipped if QuantLib is absent).

Exploration on 1,200 random bonds found every disagreement to come from two convention choices,
never from a day-count or schedule bug:

  (1) Coupon size: bondengine pays a fixed c/f on regular periods (market practice); QuantLib's
      FixedRateBond pays c * yearfrac(period), which differs when a period's day-count length is
      not 1/f of a year (ACT/360, ACT/365F, ACT/ACT ISDA always; 30/360 on Feb-end or 31st periods).
  (2) Time: bondengine counts coupon periods (w = days(settle, next)/days(reference period), +1 per
      period); QuantLib uses yearfrac * f per period and, for the first flow,
      yearfrac(start, end) - yearfrac(start, settle) ("E - A").  30/360 is not additive around the
      31st and Feb-end, so E - A and the direct count can differ by a day.

So the test (a) rebuilds QuantLib's price from bondengine's own schedule and day counts with
those two rules swapped in, which must match QuantLib to 1e-9 on every bond (proving the
differences are fully explained and our day counts agree with QuantLib's), and (b) requires
plain equality where neither rule bites: ACT/ACT ICMA always, and 30/360 bonds whose dates avoid
the 31st and month-end February.  Long first stubs are excluded: QuantLib's ICMA splits them into
quasi-coupon periods, a documented difference (SUBMISSION section 7).
"""
import random
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext

import pytest

ql = pytest.importorskip("QuantLib")

from bondengine import Bond, BusinessDayConvention, Calendar, DayCount, price_from_yield  # noqa: E402
from bondengine.dates import is_last_day_of_month  # noqa: E402
from bondengine.daycount import year_fraction  # noqa: E402

D = Decimal
HP = Context(prec=60)
NOCAL = Calendar(name="NONE", weekend=frozenset())   # QuantLib discounts to the payment date
FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}
THIRTY = (DayCount.THIRTY_360_US, DayCount.THIRTY_E_360)


def _qd(d: date):
    return ql.Date(d.day, d.month, d.year)


def _quantlib(b: Bond, settle: date, y: Decimal) -> tuple[float, float]:
    ql.Settings.instance().evaluationDate = _qd(settle)
    sched = ql.Schedule(_qd(b.issue), _qd(b.maturity), ql.Period(FREQ[b.freq]), ql.NullCalendar(),
                        ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, b.eom,
                        ql.Date(), ql.Date())
    dc = {DayCount.THIRTY_360_US: ql.Thirty360(ql.Thirty360.USA),
          DayCount.THIRTY_E_360: ql.Thirty360(ql.Thirty360.European),
          DayCount.ACT_360: ql.Actual360(), DayCount.ACT_365F: ql.Actual365Fixed(),
          DayCount.ACT_ACT_ISDA: ql.ActualActual(ql.ActualActual.ISDA),
          DayCount.ACT_ACT_ICMA: ql.ActualActual(ql.ActualActual.ISMA, sched)}[b.day_count]
    bond = ql.FixedRateBond(0, 100.0, sched, [float(b.coupon)], dc, ql.Unadjusted, 100.0, _qd(b.issue))
    clean = ql.BondFunctions.cleanPrice(bond, float(y), dc, ql.Compounded, FREQ[b.freq], _qd(settle))
    return clean, ql.BondFunctions.accruedAmount(bond, _qd(settle))


def _quantlib_rules_in_bondengine(b: Bond, settle: date, y: Decimal) -> Decimal:
    """QuantLib's clean price rebuilt from bondengine's schedule and day counts (non-ICMA)."""
    yf = lambda d1, d2: year_fraction(b.day_count, d1, d2)          # noqa: E731
    with localcontext(HP):
        ps = [p for p in b.periods if p.end > settle]
        f = D(b.freq)
        t = f * (yf(ps[0].start, ps[0].end) - yf(ps[0].start, settle))      # rule (2): E - A
        dirty = D(0)
        for k, p in enumerate(ps):
            if k:
                t += f * yf(p.start, p.end)                                 # rule (2): yearfrac * f
            amount = 100 * b.coupon * yf(p.start, p.end)                    # rule (1): c * yearfrac
            if k == len(ps) - 1:
                amount += 100
            dirty += amount * (1 + y / f) ** -t
        return dirty - 100 * b.coupon * yf(ps[0].start, settle)


def _no_30_360_adjustment(b: Bond, settle: date) -> bool:
    days = [p.start for p in b.periods] + [b.maturity, settle]
    # No 31st and no month-end February (28 Feb in a common year counts as day 30 in 30/360 US),
    # so every 30/360 count is additive and every period is exactly 360/f days.
    return all(d.day <= 28 and not (d.month == 2 and is_last_day_of_month(d)) for d in days)


def _random_bonds(n: int, seed: int = 2026):
    rng = random.Random(seed)
    for i in range(n):
        dc = list(DayCount)[i % len(DayCount)]
        freq = rng.choice([1, 2, 4, 12])
        issue = date(2012, 1, 1) + timedelta(days=rng.randrange(365 * 10))
        mat = issue + timedelta(days=rng.randrange(400, 365 * 15))
        if dc in THIRTY and i % 2 == 0:                   # half the 30/360 bonds avoid day > 28
            mat = mat.replace(day=min(mat.day, 28))
            issue = issue.replace(day=min(issue.day, 28))
        eom = is_last_day_of_month(mat) and rng.random() < 0.5
        b = Bond(issue=issue, maturity=mat, coupon=D(rng.randrange(0, 1201)) / 10000, freq=freq,
                 day_count=dc, eom=eom, calendar=NOCAL, bdc=BusinessDayConvention.UNADJUSTED)
        settle = issue + timedelta(days=rng.randrange((mat - issue).days - 1))
        if dc in THIRTY and i % 2 == 0:
            settle = settle.replace(day=min(settle.day, 28))
            if settle < issue:
                settle = issue
        yield b, settle, D(rng.randrange(100, 1500)) / 10000


CASES = list(_random_bonds(240))


@pytest.mark.parametrize("b,settle,y", CASES, ids=[f"{c[0].day_count.value}-{i}" for i, c in enumerate(CASES)])
def test_against_quantlib(b, settle, y):
    q_clean, q_acc = _quantlib(b, settle, y)
    r = price_from_yield(b, settle, y)
    assert abs(float(r.accrued) - q_acc) < 1e-9                         # accrued: same for all
    if b.day_count is DayCount.ACT_ACT_ICMA:
        assert abs(float(r.clean) - q_clean) < 1e-9                     # identical conventions
        return
    # Every difference is explained by rules (1) and (2), using our own day-count functions.
    assert abs(float(_quantlib_rules_in_bondengine(b, settle, y)) - q_clean) < 1e-9
    if b.day_count in THIRTY and _no_30_360_adjustment(b, settle):
        assert abs(float(r.clean) - q_clean) < 1e-9                     # and none bite here


def test_crosscheck_covers_both_regimes():
    icma = sum(c[0].day_count is DayCount.ACT_ACT_ICMA for c in CASES)
    plain_30 = sum(c[0].day_count in THIRTY and _no_30_360_adjustment(c[0], c[1]) for c in CASES)
    assert icma >= 30 and plain_30 >= 30
