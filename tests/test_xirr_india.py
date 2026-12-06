"""XIRR yield (Indian corporate-bond convention) and injected Indian holiday calendars."""
from datetime import date
from decimal import Context, Decimal, localcontext
from pathlib import Path

import pytest

from bondengine import WEEKENDS, Bond, Calendar, DayCount, price_from_yield, yield_from_price
from bondengine.batch import calendar_for, price_csv
from bondengine.xirr import pv_at_xirr, xirr_from_dirty

D = Decimal
HP = Context(prec=80)
DATA = Path(__file__).resolve().parents[1] / "data"


def test_zero_coupon_xirr_closed_form_and_why_it_differs_from_street_yield():
    # 2y zero priced at a street 8% s.a. yield: P = 100 / 1.04^4.  One flow, 731 actual days
    # (2024 is a leap year), so XIRR = (100/P)^(365/731) - 1 = 1.04^(1460/731) - 1.
    b = Bond(issue=date(2024, 1, 15), maturity=date(2026, 1, 15), coupon=0, freq=2)
    s = date(2024, 1, 15)
    r = price_from_yield(b, s, "0.08")
    x = xirr_from_dirty(b, s, r.dirty)
    with localcontext(HP):
        assert abs(x - (D("1.04") ** (D(1460) / 731) - 1)) < D("1e-40")
    # Annual compounding of 8% s.a. would be 8.16%; the extra leap day pulls XIRR below it.
    assert D("0.0814") < x < D("0.0816")


def test_xirr_equals_street_yield_on_annual_365_day_periods_paid_on_schedule():
    # 16 Jan 2017 -> 2020: three 365-day years, every coupon date a business day, so each
    # XIRR exponent is an integer and both definitions reduce to the same polynomial.
    b = Bond(issue=date(2017, 1, 16), maturity=date(2020, 1, 16), coupon="0.07", freq=1,
             day_count=DayCount.ACT_365F)
    s = date(2017, 1, 16)
    r = price_from_yield(b, s, "0.065")
    assert all(p.pay_date == p.end for p in b.periods)
    assert abs(xirr_from_dirty(b, s, r.dirty) - D("0.065")) < D("1e-40")


def test_indian_holiday_moves_payment_and_lowers_xirr_but_not_street_yield():
    cal = calendar_for("IN")
    assert date(2029, 1, 26) in cal.holidays and cal is calendar_for("in")
    kw = dict(issue=date(2024, 1, 26), maturity=date(2029, 1, 26), coupon="0.091", freq=1,
              day_count=DayCount.ACT_ACT_ISDA)
    plain, india = Bond(**kw), Bond(**kw, calendar=cal)
    # 26 Jan 2029 is a Friday (Republic Day): Modified Following -> Monday 29 Jan.
    assert plain.periods[-1].pay_date == date(2029, 1, 26)
    assert india.periods[-1].pay_date == date(2029, 1, 29)
    # One flow left: XIRR has a closed form on each calendar.
    s, dirty = date(2028, 2, 1), D("101.25")
    with localcontext(HP):
        for bond, pay in ((plain, date(2029, 1, 26)), (india, date(2029, 1, 29))):
            days = (pay - s).days
            expect = (D("109.1") / dirty) ** (D(365) / days) - 1
            assert abs(xirr_from_dirty(bond, s, dirty) - expect) < D("1e-40")
    assert xirr_from_dirty(india, s, dirty) < xirr_from_dirty(plain, s, dirty)
    # Street yield counts coupon periods, not payment days: unaffected by the holiday.
    assert yield_from_price(plain, s, dirty, "dirty").ytm == yield_from_price(india, s, dirty, "dirty").ytm


def test_xirr_reprices_the_dirty_price():
    b = Bond(issue=date(2024, 1, 26), maturity=date(2029, 1, 26), coupon="0.091", freq=1,
             day_count=DayCount.ACT_ACT_ISDA, calendar=calendar_for("IN"))
    s = date(2026, 12, 7)
    r = yield_from_price(b, s, "101.50")
    x = xirr_from_dirty(b, s, r.dirty)
    assert abs(pv_at_xirr(b, s, x) - r.dirty) < D("1e-40")


def test_calendar_loading_is_strict():
    assert Calendar.from_csv(DATA / "holidays_in_sample.csv").is_business_day(date(2027, 1, 26)) is False
    with pytest.raises(ValueError, match="unknown calendar"):
        calendar_for("XX")
    assert calendar_for("") is WEEKENDS


def test_empty_holiday_file_is_rejected(tmp_path):
    f = tmp_path / "h.csv"
    f.write_text("date,holiday\n")
    with pytest.raises(ValueError, match="no holidays"):
        Calendar.from_csv(f)


def test_sample_indian_ncd_row_prices_with_xirr(tmp_path):
    rows = {r["id"]: r for r in price_csv(DATA / "sample_bonds.csv", tmp_path / "p.csv")}
    ncd = rows["IN-CORP-NCD-XIRR"]
    assert not ncd["error"] and ncd["xirr_pct"] and ncd["xirr_pct"] != ncd["ytm_pct"]
    assert all(r["xirr_pct"] for r in rows.values() if not r["error"])
