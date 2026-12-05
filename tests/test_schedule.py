from datetime import date, timedelta

import pytest
from hypothesis import given

from bondengine import WEEKENDS, BusinessDayConvention, Calendar, build_schedule
from bondengine.dates import add_months

from .strategies import bond_and_settle

BDC = BusinessDayConvention


def test_regular_schedule_is_backward_from_maturity():
    ps = build_schedule(date(2020, 1, 15), date(2022, 1, 15), 2)
    assert [p.end for p in ps] == [date(2020, 7, 15), date(2021, 1, 15), date(2021, 7, 15), date(2022, 1, 15)]
    assert all(not p.is_stub for p in ps)


def test_month_end_with_and_without_eom():
    mat = date(2024, 8, 31)
    plain = build_schedule(date(2023, 8, 31), mat, 2, eom=False)
    eom = build_schedule(date(2023, 8, 31), mat, 2, eom=True)
    assert [p.end for p in plain] == [date(2024, 2, 29), date(2024, 8, 31)]
    assert [p.end for p in eom] == [date(2024, 2, 29), date(2024, 8, 31)]
    # Maturity 28 Feb 2023 (non-leap): EOM rolls the intermediate Aug date to the 31st.
    e = build_schedule(date(2022, 2, 28), date(2023, 2, 28), 2, eom=True)
    p = build_schedule(date(2022, 2, 28), date(2023, 2, 28), 2, eom=False)
    assert e[0].end == date(2022, 8, 31) and p[0].end == date(2022, 8, 28)


def test_eom_requires_month_end_maturity():
    with pytest.raises(ValueError):
        build_schedule(date(2020, 1, 1), date(2022, 1, 15), 2, eom=True)


def test_short_and_long_first_stub():
    short = build_schedule(date(2020, 3, 1), date(2022, 1, 15), 2)
    assert short[0].start == date(2020, 3, 1) and short[0].end == date(2020, 7, 15)
    assert short[0].ref_start == date(2020, 1, 15) and short[0].is_stub
    long_ = build_schedule(date(2020, 3, 1), date(2022, 1, 15), 2, long_first_stub=True)
    assert long_[0].end == date(2021, 1, 15) and long_[0].ref_start == date(2020, 7, 15)
    assert len(long_) == len(short) - 1


def test_issue_on_grid_has_no_stub():
    ps = build_schedule(date(2020, 7, 15), date(2022, 1, 15), 2, long_first_stub=True)
    assert ps[0].start == date(2020, 7, 15) and not ps[0].is_stub


def test_bad_inputs():
    with pytest.raises(ValueError):
        build_schedule(date(2020, 1, 1), date(2020, 1, 1), 2)
    with pytest.raises(ValueError):
        build_schedule(date(2020, 1, 1), date(2021, 1, 1), 5)


def test_business_day_rolls():
    cal = Calendar(holidays=frozenset({date(2021, 5, 31)}))  # Monday holiday
    sat, sun = date(2021, 5, 29), date(2021, 5, 30)
    assert cal.adjust(sat, BDC.FOLLOWING) == date(2021, 6, 1)
    assert cal.adjust(sat, BDC.PRECEDING) == date(2021, 5, 28)
    # Modified Following must not cross into June -> goes back to Friday 28 May.
    assert cal.adjust(sun, BDC.MODIFIED_FOLLOWING) == date(2021, 5, 28)
    assert cal.adjust(sun, BDC.UNADJUSTED) == sun
    assert cal.adjust(date(2021, 6, 1), BDC.MODIFIED_PRECEDING) == date(2021, 6, 1)


def test_payment_dates_are_business_days():
    cal = Calendar(holidays=frozenset({date(2021, 1, 1), date(2021, 7, 15)}))
    for p in build_schedule(date(2020, 1, 15), date(2023, 1, 15), 2, calendar=cal):
        assert cal.is_business_day(p.pay_date)


@given(bond_and_settle())
def test_schedule_invariants(bs):
    bond, _ = bs
    ps = bond.periods
    assert ps[-1].end == bond.maturity and ps[0].start == bond.issue
    for a, b in zip(ps, ps[1:]):
        assert a.end == b.start            # contiguous, no gaps/overlaps
    for p in ps:
        assert p.start < p.end and p.ref_start < p.ref_end == p.end
        assert WEEKENDS.is_business_day(p.pay_date)
        if not p.is_stub:                  # regular period == exactly 12/freq months apart
            assert p.start == add_months(p.end, -12 // bond.freq, bond.maturity.day, bond.eom)
    assert all(not p.is_stub for p in ps[1:])   # only the first period can be a stub
    assert ps[0].end - ps[0].start <= timedelta(days=366 * 2)
