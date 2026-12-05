"""Zero-curve (market data) pricing and z-spread.

Curve: continuously-compounded zero rates on ACT/365F at pillar dates, interpolated
log-linearly on discount factors (== piecewise-constant forward rates, always positive
forwards if the pillar DFs are decreasing).  Flat zero-rate extrapolation outside the pillars.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from .bond import Bond, to_decimal
from .pricing import CTX, remaining_flows
from .solver import safeguarded_newton

ZERO = Decimal(0)
ONE = Decimal(1)


@dataclass(frozen=True)
class ZeroCurve:
    valuation: date
    pillar_dates: tuple[date, ...]
    zero_rates: tuple[Decimal, ...]  # continuous compounding, ACT/365F

    def __post_init__(self) -> None:
        object.__setattr__(self, "pillar_dates", tuple(self.pillar_dates))
        object.__setattr__(self, "zero_rates", tuple(to_decimal(z) for z in self.zero_rates))
        if not self.pillar_dates or len(self.pillar_dates) != len(self.zero_rates):
            raise ValueError("need >= 1 pillar and one zero rate per pillar")
        if self.pillar_dates[0] <= self.valuation:
            raise ValueError("pillars must be after the valuation date")
        if any(b <= a for a, b in zip(self.pillar_dates, self.pillar_dates[1:])):
            raise ValueError("pillar dates must be strictly increasing")

    def t(self, d: date) -> Decimal:
        return Decimal((d - self.valuation).days) / 365

    def discount_factor(self, d: date) -> Decimal:
        with localcontext(CTX):
            t = self.t(d)
            if t <= 0:
                return ONE
            ts = [self.t(p) for p in self.pillar_dates]
            if t <= ts[0]:
                ln_df = -self.zero_rates[0] * t
            elif t >= ts[-1]:
                ln_df = -self.zero_rates[-1] * t
            else:
                i = bisect_right(ts, t) - 1
                l0, l1 = -self.zero_rates[i] * ts[i], -self.zero_rates[i + 1] * ts[i + 1]
                ln_df = l0 + (l1 - l0) * (t - ts[i]) / (ts[i + 1] - ts[i])
            return ln_df.exp()


@dataclass(frozen=True)
class CurvePrice:
    dirty: Decimal
    clean: Decimal
    accrued: Decimal
    z_spread: Decimal


def _check(curve: ZeroCurve, settle: date) -> None:
    if curve.valuation != settle:
        raise ValueError("curve valuation date must equal the settlement date")


def price_with_curve(bond: Bond, settle: date, curve: ZeroCurve, z_spread=0) -> CurvePrice:
    """PV of remaining flows on their (business-day adjusted) payment dates."""
    _check(curve, settle)
    z = to_decimal(z_spread)
    with localcontext(CTX):
        fl = remaining_flows(bond, settle)
        dirty = ZERO
        for a, pay in zip(fl.amounts(), fl.pay_dates):
            t = max(ZERO, curve.t(pay))
            dirty += a * curve.discount_factor(pay) * (-z * t).exp()
        return CurvePrice(dirty=dirty, clean=dirty - fl.accrued, accrued=fl.accrued, z_spread=z)


def z_spread_from_price(bond: Bond, settle: date, curve: ZeroCurve, clean_price) -> CurvePrice:
    """Constant continuously-compounded spread over the curve that reprices the bond."""
    _check(curve, settle)
    with localcontext(CTX):
        fl = remaining_flows(bond, settle)
        target = to_decimal(clean_price) + fl.accrued
        legs = [(a, max(ZERO, curve.t(pay)), curve.discount_factor(pay))
                for a, pay in zip(fl.amounts(), fl.pay_dates)]

        def fn(z: Decimal) -> tuple[Decimal, Decimal]:
            g = dg = ZERO
            for a, t, df in legs:
                term = a * df * (-z * t).exp()
                g += term
                dg -= term * t
            return g - target, dg

        lo, hi = Decimal(-1), Decimal(1)
        for _ in range(12):
            if fn(lo)[0] > 0:
                break
            lo *= 2
        else:
            raise ValueError("price too high for any spread")
        for _ in range(12):
            if fn(hi)[0] < 0:
                break
            hi *= 2
        else:
            raise ValueError("price too low for any spread")
        z = safeguarded_newton(fn, lo, hi, ZERO, tol=Decimal("1e-28"))
    return price_with_curve(bond, settle, curve, z)
