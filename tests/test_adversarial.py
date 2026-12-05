"""Hand-derived known answers for adversarial term sheets the random strategies rarely hit."""
from datetime import date
from decimal import Context, Decimal, localcontext

import numpy as np
import pytest

from bondengine import Bond, DayCount, build_schedule, price_from_yield, remaining_flows, yield_from_price
from bondengine.fast import BondBook, dirty_from_yield

D = Decimal
HP = Context(prec=80)


@pytest.mark.parametrize("eom,aug", [(False, 29), (True, 31)])
def test_maturity_on_29_february(eom, aug):
    # Anchor 29: Feb clips to 28 in non-leap years, Aug keeps 29; EOM rolls Aug to the 31st.
    ends = [p.end for p in build_schedule(date(2020, 2, 29), date(2028, 2, 29), 2, eom=eom)]
    assert ends[-5:] == [date(2026, 2, 28), date(2026, 8, aug), date(2027, 2, 28),
                         date(2027, 8, aug), date(2028, 2, 29)]
    for dc in DayCount:                               # y == coupon on the clipped 28 Feb coupon date
        b = Bond(issue=date(2020, 2, 29), maturity=date(2028, 2, 29), coupon="0.06", freq=2,
                 day_count=dc, eom=eom)
        r = price_from_yield(b, date(2027, 2, 28), "0.06")
        assert abs(r.dirty - 100) < D("1e-40") and r.accrued == 0


def test_29_february_maturity_30_360_us_counts():
    # Period 28 Feb 2027 -> 29 Aug 2027 under 30/360 US: d1 is end-Feb -> 30, so
    # 180 + (29 - 30) = 179 days.  Settle 28 Aug: 1 day left, 178 accrued.
    b = Bond(issue=date(2020, 2, 29), maturity=date(2028, 2, 29), coupon="0.06", freq=2)
    fl = remaining_flows(b, date(2027, 8, 28))
    with localcontext(HP):
        assert abs(fl.w - D(1) / 179) < D("1e-45") and abs(fl.accrued - D(6) * 178 / 360) < D("1e-45")
    assert fl.n == 2


@pytest.mark.parametrize("eom,ends", [
    (False, [date(2023, 12, 30), date(2024, 1, 30), date(2024, 2, 29), date(2024, 3, 30), date(2024, 4, 30)]),
    (True, [date(2023, 12, 31), date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31), date(2024, 4, 30)]),
])
def test_monthly_schedule_with_and_without_eom(eom, ends):
    assert [p.end for p in build_schedule(date(2023, 11, 30), date(2024, 4, 30), 12, eom=eom)] == ends


@pytest.mark.parametrize("dc", list(DayCount))
def test_monthly_eom_par_and_fast_parity_across_leap_february(dc):
    b = Bond(issue=date(2023, 1, 31), maturity=date(2025, 4, 30), coupon="0.09", freq=12,
             day_count=dc, eom=True)
    r = price_from_yield(b, date(2024, 2, 29), "0.09")
    assert abs(r.dirty - 100) < D("1e-40") and r.accrued == 0
    s = date(2024, 2, 15)
    book = BondBook.from_bonds([b], [s])
    assert abs(dirty_from_yield(book, np.array([0.09]))[0] - float(price_from_yield(b, s, "0.09").dirty)) <= 1e-9


@pytest.mark.parametrize("y", ["-0.005", "-0.05", "-0.5", "-0.99"])
def test_deeply_negative_yields_on_a_zero_are_exact(y):
    # 30/360 annual zero, settle 3 Mar 2021: days to 15 Jan 2022 = 360 - 60 + 12 = 312,
    # then 28 whole years => t = 28 + 312/360 periods; P = 100 (1+y)^-t, Macaulay = t.
    b = Bond(issue=date(2020, 1, 15), maturity=date(2050, 1, 15), coupon=0, freq=1)
    s = date(2021, 3, 3)
    r = price_from_yield(b, s, y)
    with localcontext(HP):
        t = 28 + D(312) / 360
        assert abs(r.dirty / (100 / (1 + D(y)) ** t) - 1) < D("1e-45")
        assert abs(r.macaulay - t) < D("1e-40")
    assert r.dirty > 100 and abs(yield_from_price(b, s, r.clean).ytm - D(y)) < D("1e-40")


@pytest.mark.parametrize("dc,ref_days,coupon_days", [
    (DayCount.THIRTY_360_US, 180, 1),     # ref period 2 Jul 2023 -> 2 Jan 2024, 30/360
    (DayCount.ACT_365F, 184, 1),          # same period, actual days
])
def test_one_day_bond(dc, ref_days, coupon_days):
    # Short stub of 1 day: coupon = 4 * 1/ref, discounted over w = 1/ref of a period.
    b = Bond(issue=date(2024, 1, 1), maturity=date(2024, 1, 2), coupon="0.08", freq=2, day_count=dc)
    r = price_from_yield(b, date(2024, 1, 1), "0.08")
    with localcontext(HP):
        expect = (100 + D(4) * coupon_days / ref_days) * D("1.04") ** (-D(1) / ref_days)
        assert abs(r.dirty - expect) < D("1e-45")
    assert r.accrued == 0 and abs(yield_from_price(b, date(2024, 1, 1), r.clean).ytm - D("0.08")) < D("1e-30")


def test_zero_coupon_with_stub_is_pure_discounting():
    # Issue 1 Mar 2020 off the 15 Jan/Jul grid.  Settle 10 May 2020 under 30/360:
    # 65 days to 15 Jul over a 180-day reference period, then 9 more periods.
    for long_stub in (False, True):
        b = Bond(issue=date(2020, 3, 1), maturity=date(2025, 1, 15), coupon=0, freq=2,
                 long_first_stub=long_stub)
        r = price_from_yield(b, date(2020, 5, 10), "0.05")
        with localcontext(HP):
            t = 9 + D(65) / 180
            assert abs(r.clean - 100 / D("1.025") ** t) < D("1e-40")
            assert abs(r.macaulay - t / 2) < D("1e-40")
        assert r.accrued == 0 and r.clean == r.dirty
