"""Core system invariants, checked on adversarial random bonds (Hypothesis, derandomized)."""
from datetime import timedelta
from decimal import Decimal, localcontext

from hypothesis import assume, given
from hypothesis import strategies as st

import pytest

from bondengine import Bond, DayCount, price_from_yield, remaining_flows, yield_from_price
from bondengine.pricing import CTX

from .strategies import bond_and_settle, yields

D = Decimal


def degenerate(bond, settle):
    """30/360 can count zero days to maturity; price is then flat in yield (documented edge)."""
    fl = remaining_flows(bond, settle)
    return fl.n == 1 and fl.w == 0


@given(bond_and_settle(), yields)
def test_round_trip_yield_price_yield(bs, y):
    bond, settle = bs
    assume(not degenerate(bond, settle))            # degenerate case has its own test below
    r = price_from_yield(bond, settle, y)
    back = yield_from_price(bond, settle, r.clean)
    assert abs(back.ytm - y) < D("1e-12")
    assert abs(back.dirty - r.dirty) < D("1e-20")


@given(bond_and_settle(), yields)
def test_clean_plus_accrued_is_dirty_and_accrued_bounded(bs, y):
    bond, settle = bs
    r = price_from_yield(bond, settle, y)
    with localcontext(CTX):                         # exact up to the 50-digit working precision
        assert abs(r.clean + r.accrued - r.dirty) < D("1e-45")
    assert r.accrued >= 0
    # accrued never exceeds one (stub-scaled) coupon by more than the day-count slack
    assert r.accrued <= bond.regular_coupon * D("2.1") + D("1e-9") or bond.long_first_stub


@given(bond_and_settle(), yields, st.integers(min_value=1, max_value=500))
def test_price_strictly_decreasing_in_yield(bs, y, bump_bp):
    bond, settle = bs
    assume(not degenerate(bond, settle))
    y2 = y + D(bump_bp) / 10000
    assert price_from_yield(bond, settle, y2).dirty < price_from_yield(bond, settle, y).dirty


@given(bond_and_settle(min_tenor_days=400))
def test_par_at_coupon_date_when_yield_equals_coupon(bs):
    bond, _ = bs
    periods = bond.periods
    assume(len(periods) >= 2)
    settle = periods[0].end                        # a real coupon date; next period is regular
    r = price_from_yield(bond, settle, bond.coupon)
    assert abs(r.dirty - 100) < D("1e-30") and r.accrued == 0 and abs(r.clean - 100) < D("1e-30")


@given(bond_and_settle(min_tenor_days=2), st.integers(min_value=0, max_value=2000))
def test_pull_to_par_one_day_before_maturity(bs, y_bp):
    bond, _ = bs
    settle = bond.maturity - timedelta(days=1)
    assume(settle >= bond.issue)
    r = price_from_yield(bond, settle, D(y_bp) / 10000)
    assert abs(r.clean - 100) < D(1)               # clean price -> redemption at maturity


@given(bond_and_settle(), yields)
def test_risk_measures_are_sane_and_match_finite_differences(bs, y):
    bond, settle = bs
    assume(not degenerate(bond, settle))
    r = price_from_yield(bond, settle, y)
    assert r.macaulay > 0 and r.convexity > 0 and r.dv01 > 0
    assert r.macaulay <= D((bond.maturity - settle).days) / 365 * D("1.05") + D("0.01")
    h = D("0.0001")
    up, dn = price_from_yield(bond, settle, y + h).dirty, price_from_yield(bond, settle, y - h).dirty
    assert abs((dn - up) / 2 - r.dv01) / r.dv01 < D("1e-5")                    # DV01
    assert abs((up + dn - 2 * r.dirty) / (h * h * r.dirty) - r.convexity) / r.convexity < D("1e-4")


@given(bond_and_settle(), yields)
def test_bit_identical_repeat_runs(bs, y):
    bond, settle = bs
    a, b = price_from_yield(bond, settle, y), price_from_yield(bond, settle, y)
    assert a == b and str(a.dirty) == str(b.dirty)


@given(bond_and_settle(), st.integers(min_value=1, max_value=400000))
def test_arbitrary_clean_prices_round_trip(bs, price_millis):
    """Solver robustness: any attainable clean price in (0.001, 400] must invert exactly."""
    bond, settle = bs
    px = D(price_millis) / 1000
    try:
        r = yield_from_price(bond, settle, px)
    except ValueError:
        return                                      # price unattainable for y > -freq: rejected loudly
    assert abs(price_from_yield(bond, settle, r.ytm).clean - px) < D("1e-18")


def test_zero_day_count_time_to_maturity_is_rejected_not_mis_solved():
    """30/360 US counts 30 Mar -> 31 Mar as 0 days: price is flat in y, so the yield is
    unidentifiable.  Pricing works; yield solving must fail loudly with a clear message."""
    from datetime import date
    b = Bond(issue=date(2000, 4, 21), maturity=date(2027, 3, 31), coupon=0, freq=1,
             day_count=DayCount.THIRTY_360_US)
    s = date(2027, 3, 30)
    assert price_from_yield(b, s, "0.05").dirty == 100
    with pytest.raises(ValueError, match="not identifiable"):
        yield_from_price(b, s, 100)
    # The NumPy path must agree: no yield, so NaN (never a made-up number).
    import numpy as np
    from bondengine.fast import BondBook, yield_from_dirty
    assert np.isnan(yield_from_dirty(BondBook.from_bonds([b], [s]), np.array([100.0])))[0]
