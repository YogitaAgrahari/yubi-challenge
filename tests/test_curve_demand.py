import math
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext

import numpy as np
import pytest

from bondengine import Bond, BusinessDayConvention, DayCount, ZeroCurve, price_with_curve, z_spread_from_price
from bondengine.demand import (estimate_elasticity, markup_price, point_elasticity,
                               revenue_change_pct, t_quantile)

D = Decimal
HP = Context(prec=80)
VAL = date(2024, 1, 15)


def _curve(rate="0.05"):
    return ZeroCurve(VAL, [VAL + timedelta(days=365 * k) for k in (1, 5, 10)], [rate, rate, rate])


def test_flat_curve_discount_factor_is_exponential():
    c = _curve()
    d = VAL + timedelta(days=730)
    with localcontext(HP):
        assert abs(c.discount_factor(d) - (D(-2) * D("0.05")).exp()) < D("1e-40")
    assert c.discount_factor(VAL) == 1


def test_curve_pricing_matches_analytic_pv_on_flat_curve():
    b = Bond(issue=VAL, maturity=date(2029, 1, 15), coupon="0.06", freq=2,
             day_count=DayCount.ACT_365F, bdc=BusinessDayConvention.UNADJUSTED)
    c = _curve()
    got = price_with_curve(b, VAL, c)
    with localcontext(HP):
        expect = sum((D(3) + (D(100) if p.end == b.maturity else 0))
                     * (-D("0.05") * D((p.end - VAL).days) / 365).exp() for p in b.periods)
        assert abs(got.dirty - expect) < D("1e-30")


def test_discount_factors_are_monotone_and_interpolation_is_continuous():
    c = ZeroCurve(VAL, [VAL + timedelta(days=365 * k) for k in (1, 2, 5)], ["0.03", "0.04", "0.05"])
    ds = [c.discount_factor(VAL + timedelta(days=k)) for k in range(0, 365 * 8, 30)]
    assert all(a > b for a, b in zip(ds, ds[1:]))
    p = VAL + timedelta(days=730)
    assert abs(c.discount_factor(p) - c.discount_factor(p - timedelta(days=1))) < D("0.001")


def test_z_spread_round_trip():
    b = Bond(issue=VAL, maturity=date(2031, 1, 15), coupon="0.07", freq=2)
    c = _curve("0.045")
    target = price_with_curve(b, VAL, c, "0.0123")
    got = z_spread_from_price(b, VAL, c, target.clean)
    assert abs(got.z_spread - D("0.0123")) < D("1e-20")


def test_curve_validation():
    with pytest.raises(ValueError):
        ZeroCurve(VAL, [VAL], ["0.05"])
    with pytest.raises(ValueError):
        ZeroCurve(VAL, [VAL + timedelta(days=9), VAL + timedelta(days=5)], ["0.05", "0.05"])
    with pytest.raises(ValueError):
        price_with_curve(Bond(issue=VAL, maturity=date(2031, 1, 15), coupon="0.07"),
                         VAL + timedelta(days=1), _curve())


def test_elasticity_recovers_true_value_and_ci_covers_it():
    rng = np.random.default_rng(11)
    p = rng.uniform(95, 105, 400)
    q = 1e6 * p ** -3.2 * np.exp(rng.normal(0, 0.05, 400))
    fit = estimate_elasticity(p, q)
    assert fit.ci_low < -3.2 < fit.ci_high and abs(fit.elasticity + 3.2) < 0.25
    assert fit.regime.startswith("elastic") and fit.r_squared > 0.5


def test_elasticity_exact_fit_and_validation():
    p = np.array([90.0, 95.0, 100.0, 105.0, 110.0])
    fit = estimate_elasticity(p, 5e5 * p ** -2.0)
    assert abs(fit.elasticity + 2.0) < 1e-9 and fit.std_err < 1e-9
    with pytest.raises(ValueError):
        estimate_elasticity([1, 1, 1, 1], [1, 2, 3, 4])
    with pytest.raises(ValueError):
        estimate_elasticity([1, 2, -3, 4], [1, 2, 3, 4])


def test_point_elasticity_revenue_and_markup():
    assert abs(point_elasticity(lambda p: 7 * p ** -1.7, 98.0) + 1.7) < 1e-6
    assert abs(point_elasticity(lambda p: 1000 - 4 * p, 100.0) - (-4 * 100 / 600)) < 1e-5
    assert revenue_change_pct(-2.0, 10.0) < 0 < revenue_change_pct(-0.5, 10.0)
    assert math.isclose(markup_price(50.0, -3.0), 75.0)
    with pytest.raises(ValueError):
        markup_price(50.0, -0.8)


def test_t_quantile_accuracy():
    assert abs(t_quantile(0.975, 10) - 2.2281) < 5e-3
    assert abs(t_quantile(0.975, 100) - 1.9840) < 1e-3
