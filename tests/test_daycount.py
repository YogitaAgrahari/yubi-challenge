from datetime import date
from decimal import Decimal

import pytest

from bondengine import DayCount, days_between, year_fraction
from bondengine.dates import add_months


def test_30_360_us_vs_eurobond_differ_where_they_should():
    # Day 29 -> 31: US keeps 31 (start day < 30), Eurobond clips it to 30.
    assert days_between(DayCount.THIRTY_360_US, date(2007, 1, 29), date(2007, 3, 31)) == 62
    assert days_between(DayCount.THIRTY_E_360, date(2007, 1, 29), date(2007, 3, 31)) == 61


@pytest.mark.parametrize("d1,d2,expected", [
    (date(2007, 1, 31), date(2007, 2, 28), 28),     # start 31->30, end Feb28 not adjusted
    (date(2007, 2, 28), date(2008, 2, 29), 360),    # both last-of-Feb -> both 30
    (date(2007, 1, 31), date(2007, 3, 31), 60),
    (date(2020, 2, 29), date(2020, 8, 31), 180),    # d1 Feb-EOM -> 30; d2 31 & d1>=30 -> 30
])
def test_30_360_us_vectors(d1, d2, expected):
    assert days_between(DayCount.THIRTY_360_US, d1, d2) == expected


def test_act_act_isda_matches_published_isda_example():
    # ISDA 2006 definitions: 1 Nov 2003 -> 1 May 2004 = 61/365 + 121/366 = 0.497724
    yf = year_fraction(DayCount.ACT_ACT_ISDA, date(2003, 11, 1), date(2004, 5, 1))
    assert yf == Decimal(61) / 365 + Decimal(121) / 366
    assert round(float(yf), 6) == 0.497724


def test_simple_act_conventions():
    assert year_fraction(DayCount.ACT_360, date(2020, 1, 1), date(2020, 7, 1)) == Decimal(182) / 360
    assert year_fraction(DayCount.ACT_365F, date(2020, 1, 1), date(2021, 1, 1)) == Decimal(366) / 365


def test_icma_uses_reference_period():
    yf = year_fraction(DayCount.ACT_ACT_ICMA, date(2020, 1, 15), date(2020, 4, 15),
                       ref_start=date(2020, 1, 15), ref_end=date(2020, 7, 15), freq=2)
    assert yf == Decimal(91) / (2 * Decimal(182))
    with pytest.raises(ValueError):
        year_fraction(DayCount.ACT_ACT_ICMA, date(2020, 1, 15), date(2020, 4, 15))


def test_antisymmetry_and_zero():
    a, b = date(2019, 5, 31), date(2021, 2, 28)
    for dc in (DayCount.THIRTY_360_US, DayCount.ACT_365F, DayCount.ACT_ACT_ISDA):
        assert year_fraction(dc, a, a) == 0
        assert year_fraction(dc, a, b) == -year_fraction(dc, b, a)


def test_parse_aliases_and_ambiguity():
    assert DayCount.parse("30/360") is DayCount.THIRTY_360_US
    assert DayCount.parse("act/365") is DayCount.ACT_365F
    assert DayCount.parse("ACT/ACT ICMA") is DayCount.ACT_ACT_ICMA
    with pytest.raises(ValueError, match="ambiguous"):
        DayCount.parse("ACT/ACT")


def test_add_months_has_no_drift():
    assert add_months(date(2021, 8, 31), -6, anchor_day=31) == date(2021, 2, 28)
    assert add_months(date(2021, 8, 31), -12, anchor_day=31) == date(2020, 8, 31)
    assert add_months(date(2020, 8, 31), -6, anchor_day=31) == date(2020, 2, 29)
