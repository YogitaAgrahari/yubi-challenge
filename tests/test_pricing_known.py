"""Known-answer tests against published reference values (Microsoft Excel documentation)."""
from datetime import date
from decimal import Context, Decimal, localcontext

import pytest

from bondengine import Bond, DayCount, price_from_yield, yield_from_price

D = Decimal
HP = Context(prec=80)   # oracle arithmetic must be more precise than the 50-digit engine


def test_excel_price_example():
    # Excel PRICE(2008-02-15, 2017-11-15, 5.75%, 6.5%, 100, 2, 0) = 94.63436162
    b = Bond(issue=date(2007, 11, 15), maturity=date(2017, 11, 15), coupon="0.0575", freq=2)
    r = price_from_yield(b, date(2008, 2, 15), "0.065")
    assert round(r.clean, 8) == D("94.63436162")
    assert r.accrued == D("1.4375")        # 90/360 * 5.75


def test_excel_yield_example():
    # Excel YIELD(2008-02-15, 2016-11-15, 5.75%, 95.04287, 100, 2, 0) ~= 6.5%
    b = Bond(issue=date(2007, 11, 15), maturity=date(2016, 11, 15), coupon="0.0575", freq=2)
    r = yield_from_price(b, date(2008, 2, 15), "95.04287")
    assert abs(r.ytm - D("0.065")) < D("1e-7")      # price in the doc is rounded to 5dp


def test_excel_duration_and_mduration_examples():
    # Excel DURATION = 5.993775, MDURATION = 5.73567 (settle on a coupon date, ACT/ACT, 8% @ 9%)
    b = Bond(issue=date(2007, 7, 1), maturity=date(2016, 1, 1), coupon="0.08", freq=2,
             day_count=DayCount.ACT_ACT_ICMA)
    r = price_from_yield(b, date(2008, 1, 1), "0.09")
    assert round(r.macaulay, 6) == D("5.993775")
    assert round(r.modified, 5) == D("5.73567")


def test_zero_coupon_closed_form():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2025, 1, 15), coupon=0, freq=2)
    r = price_from_yield(b, date(2020, 1, 15), "0.05")
    with localcontext(HP):
        assert abs(r.clean - 100 / D("1.025") ** 10) < D("1e-40")
        assert abs(r.macaulay - D(5)) < D("1e-40")   # duration of a zero == its maturity
    assert r.accrued == 0


def test_par_bond_has_price_100_and_duration_matches_annuity_formula():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2030, 1, 15), coupon="0.06", freq=1)
    r = price_from_yield(b, date(2020, 1, 15), "0.06")
    with localcontext(HP):
        assert abs(r.dirty - 100) < D("1e-40")
        # Macaulay duration of a 10y 6% annual par bond = (1+y)/y * (1 - (1+y)^-n) = 7.8017
        assert abs(r.macaulay - (D("1.06") / D("0.06")) * (1 - D("1.06") ** -10)) < D("1e-30")


def test_semiannual_ten_year_textbook_value():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2030, 1, 15), coupon="0.05", freq=2)
    r = price_from_yield(b, date(2020, 1, 15), "0.06")
    with localcontext(HP):                          # independent annuity closed form
        v = 1 / D("1.03")
        closed = D("2.5") * (1 - v**20) / D("0.03") + 100 * v**20
        assert abs(r.clean - closed) < D("1e-30")
    assert round(r.clean, 4) == D("92.5613")


def test_accrued_interest_by_convention():
    kw = dict(issue=date(2020, 1, 15), maturity=date(2025, 1, 15), coupon="0.06", freq=2)
    s = date(2020, 4, 15)   # 3 months into the period
    assert price_from_yield(Bond(**kw, day_count=DayCount.THIRTY_360_US), s, "0.06").accrued == D("1.5")
    tol = D("1e-40")
    with localcontext(HP):
        for dc, expect in [(DayCount.ACT_ACT_ICMA, D(3) * 91 / 182), (DayCount.ACT_365F, D(6) * 91 / 365),
                           (DayCount.ACT_360, D(6) * 91 / 360)]:
            assert abs(price_from_yield(Bond(**kw, day_count=dc), s, "0.06").accrued - expect) < tol


def test_bad_inputs():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2025, 1, 15), coupon="0.06")
    with pytest.raises(ValueError):
        price_from_yield(b, date(2025, 1, 15), "0.05")        # settle on maturity
    with pytest.raises(ValueError):
        price_from_yield(b, date(2019, 1, 15), "0.05")        # before issue
    with pytest.raises(ValueError):
        price_from_yield(b, date(2021, 1, 15), "-3")          # 1+y/f <= 0
    with pytest.raises(ValueError):
        yield_from_price(b, date(2021, 1, 15), "-5")
    with pytest.raises(ValueError):
        Bond(issue=date(2020, 1, 15), maturity=date(2025, 1, 15), coupon="-0.01")


def test_extreme_prices_still_solve():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2050, 1, 15), coupon="0.06", freq=2)
    s = date(2021, 3, 3)
    for px in ("1", "5", "250"):
        r = yield_from_price(b, s, px)
        assert abs(price_from_yield(b, s, r.ytm).clean - D(px)) < D("1e-20")
