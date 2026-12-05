"""Decimal reference path vs NumPy fast path: exact-parity contract (|dP| <= 1e-9)."""
from datetime import date

import numpy as np
from hypothesis import assume, given
from hypothesis import strategies as st

from bondengine import Bond, price_from_yield, remaining_flows, yield_from_price
from bondengine.fast import (BondBook, clean_from_yield, dirty_from_yield, risk_bump,
                             yield_from_dirty)

from .strategies import bond_and_settle, yields


@given(bond_and_settle(), yields)
def test_dirty_price_parity(bs, y):
    bond, settle = bs
    book = BondBook.from_bonds([bond], [settle])
    ref = price_from_yield(bond, settle, y)
    fast = dirty_from_yield(book, np.array([float(y)]))[0]
    assert abs(float(ref.dirty) - fast) <= 1e-9
    assert abs(float(ref.clean) - clean_from_yield(book, np.array([float(y)]))[0]) <= 1e-9


@given(bond_and_settle(), yields)
def test_yield_solver_parity(bs, y):
    bond, settle = bs
    fl = remaining_flows(bond, settle)
    assume(not (fl.n == 1 and fl.w == 0))       # flat price: yield unidentifiable (tested below)
    ref = price_from_yield(bond, settle, y)
    book = BondBook.from_bonds([bond], [settle])
    got = yield_from_dirty(book, np.array([float(ref.dirty)]))[0]
    # price-space parity is the contract (yield is ill-conditioned when dP/dy ~ 0)
    repriced = dirty_from_yield(book, np.array([got]))[0]
    assert abs(repriced - float(ref.dirty)) <= 1e-9


@given(bond_and_settle(min_tenor_days=60), yields)
def test_bump_risk_parity(bs, y):
    bond, settle = bs
    assume(not (remaining_flows(bond, settle).n == 1 and remaining_flows(bond, settle).w == 0))
    ref = price_from_yield(bond, settle, y)
    book = BondBook.from_bonds([bond], [settle])
    r = risk_bump(book, np.array([float(y)]))
    # central-difference truncation error is ~ convexity*h^2/6 (~1e-6 relative for a 25y zero)
    assert abs(r["dv01"][0] - float(ref.dv01)) <= 1e-5 * float(ref.dv01) + 1e-12


def test_zero_yield_branch_and_invalid_yield_are_handled():
    b = Bond(issue=date(2020, 1, 15), maturity=date(2030, 1, 15), coupon="0.05", freq=2)
    book = BondBook.from_bonds([b, b], [date(2021, 3, 3)] * 2)
    p = dirty_from_yield(book, np.array([0.0, -2.5]))     # y = -freq*1.25  => 1+u < 0
    assert abs(p[0] - float(price_from_yield(b, date(2021, 3, 3), "0").dirty)) < 1e-9
    assert np.isnan(p[1])
    assert np.isnan(yield_from_dirty(book, np.array([1e300, 1e300]))).all()   # unattainable => NaN
    assert np.isnan(yield_from_dirty(book, np.array([0.0, -5.0]))).all()      # non-positive => NaN


def test_batch_yield_solver_matches_reference_on_a_mixed_book():
    rng = np.random.default_rng(7)
    bonds, settles, prices = [], [], []
    for i in range(200):
        issue = date(2015 + i % 8, 1 + i % 12, 1 + i % 28)
        mat = date(issue.year + 2 + i % 20, 1 + (i * 5) % 12, 1 + (i * 3) % 28)
        b = Bond(issue=issue, maturity=mat, coupon=f"0.0{i % 10}", freq=[1, 2, 4][i % 3])
        bonds.append(b)
        settles.append(issue)
        prices.append(float(rng.uniform(60, 130)))
    book = BondBook.from_bonds(bonds, settles)
    got = yield_from_dirty(book, np.array(prices) + book.accrued)
    for b, s, px, y in zip(bonds, settles, prices, got):
        assert abs(float(yield_from_price(b, s, str(px)).ytm) - y) < 1e-9


def test_long_dated_high_price_bonds_converge_regression():
    """Regression: price-space Newton overshot to y ~ -0.8 on 100+ period, high-coupon,
    near-zero-yield bonds (prices ~1000) and exhausted the iteration cap."""
    rng = np.random.default_rng(2026)
    n = 20000
    freq = rng.choice([1.0, 2.0, 4.0, 12.0], n)
    c = 100 * rng.uniform(0, 0.12, n) / freq
    book = BondBook(freq=freq, m=rng.integers(1, 120, n).astype(float), c_first=c.copy(), c_reg=c,
                    redemption=np.full(n, 100.0), w=rng.uniform(0.05, 1.0, n), accrued=np.zeros(n))
    y = rng.uniform(0.0, 0.15, n)
    got = yield_from_dirty(book, dirty_from_yield(book, y))
    assert not np.isnan(got).any()
    assert np.max(np.abs(got - y)) < 1e-8
