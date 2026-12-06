"""The schedule cache must be invisible: same periods as the uncached builder, keyed on every term."""
from datetime import date

import pytest
from hypothesis import given

from bondengine import Bond, BusinessDayConvention, Calendar, build_schedule

from .strategies import bond_and_settle


def _args(b):
    return dict(eom=b.eom, long_first_stub=b.long_first_stub, calendar=b.calendar, bdc=b.bdc)


@given(bond_and_settle())
def test_cached_schedule_equals_uncached(bs):
    b, _ = bs
    cached = build_schedule(b.issue, b.maturity, b.freq, **_args(b))
    assert cached == build_schedule.__wrapped__(b.issue, b.maturity, b.freq, **_args(b))
    assert build_schedule(b.issue, b.maturity, b.freq, **_args(b)) is cached      # a real hit
    assert b.periods == cached


def test_repeated_term_sheets_hit_the_cache():
    kw = dict(issue=date(2021, 3, 9), maturity=date(2036, 3, 9), coupon="0.071", freq=2)
    Bond(**kw)
    before = build_schedule.cache_info()
    bonds = [Bond(**kw) for _ in range(50)]
    after = build_schedule.cache_info()
    assert after.hits - before.hits == 50 and after.misses == before.misses
    assert all(x.periods is bonds[0].periods for x in bonds)


def test_calendar_and_convention_are_part_of_the_key():
    # 15 Jan 2024 is a Monday; declare it a holiday and the payment must move, not be served stale.
    mat, iss = date(2024, 1, 15), date(2023, 1, 15)
    plain = build_schedule(iss, mat, 2)
    hol = build_schedule(iss, mat, 2, calendar=Calendar(holidays=frozenset({mat})))
    assert plain[-1].pay_date == mat and hol[-1].pay_date == date(2024, 1, 16)
    pre = build_schedule(iss, mat, 2, calendar=Calendar(holidays=frozenset({mat})),
                         bdc=BusinessDayConvention.PRECEDING)
    assert pre[-1].pay_date == date(2024, 1, 12)


def test_invalid_terms_still_raise_every_time():
    for _ in range(2):                       # exceptions are never cached
        with pytest.raises(ValueError):
            build_schedule(date(2020, 1, 1), date(2021, 1, 1), 5)
