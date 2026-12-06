"""XIRR yield: the convention Indian corporate bonds are quoted on.

The investor pays the dirty price at settlement and receives each remaining cash flow on its
*actual payment date* (after business-day adjustment).  XIRR is the annually compounded rate r with

    sum_i  CF_i * (1 + r) ** -(days(settle, pay_i) / 365)  ==  dirty price

which is exactly what Excel's XIRR computes for that cash-flow table.  It differs from the
street (ISMA) yield in three ways: (1) compounding is annual, not at the coupon frequency;
(2) time is actual days / 365, not a count of coupon periods, so leap days and unequal
half-years matter; (3) it discounts to the business-day-adjusted payment date, so a holiday
that pushes a payment out lowers the yield.  On an annual bond whose periods are all exactly
365 days and paid on their scheduled dates, the two yields coincide.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext

from .bond import Bond, to_decimal
from .pricing import CTX, remaining_flows
from .solver import safeguarded_newton

ONE = Decimal(1)
DAYS_PER_YEAR = Decimal(365)


def xirr_cashflows(bond: Bond, settle: date) -> list[tuple[date, Decimal, Decimal]]:
    """(payment date, amount, years from settlement) for every remaining cash flow."""
    fl = remaining_flows(bond, settle)
    with localcontext(CTX):
        # A payment rolled to on/before settlement (e.g. Preceding) is treated as paid at t = 0.
        return [(d, a, Decimal(max(0, (d - settle).days)) / DAYS_PER_YEAR)
                for d, a in zip(fl.pay_dates, fl.amounts())]


def pv_at_xirr(bond: Bond, settle: date, rate) -> Decimal:
    """Present value at settlement of the remaining flows, discounted at XIRR ``rate``."""
    r = to_decimal(rate)
    with localcontext(CTX):
        if r <= -1:
            raise ValueError("XIRR rate must be > -100%")
        return sum((a * (ONE + r) ** -t for _, a, t in xirr_cashflows(bond, settle)), Decimal(0))


def xirr_from_dirty(bond: Bond, settle: date, dirty) -> Decimal | None:
    """Solve XIRR for a dirty price.  ``None`` if no time remains (every flow at t = 0)."""
    target = to_decimal(dirty)
    with localcontext(CTX):
        if target <= 0:
            raise ValueError("dirty price must be positive")
        legs = [(a, t) for _, a, t in xirr_cashflows(bond, settle)]
        if all(t == 0 for _, t in legs):
            return None

        def fn(r: Decimal) -> tuple[Decimal, Decimal]:
            g = dg = Decimal(0)
            base = ONE + r
            for a, t in legs:
                term = a * base ** -t
                g += term
                dg -= t * term / base
            return g - target, dg

        lo = Decimal("-1") + Decimal("1e-15")
        if fn(lo)[0] <= 0:
            raise ValueError("price is not attainable for any XIRR > -100%")
        hi = ONE
        for _ in range(60):
            if fn(hi)[0] <= 0:
                break
            hi *= 2
        else:
            raise ValueError("price too low: no XIRR found")
        return safeguarded_newton(fn, lo, hi, Decimal("0.08"), tol=Decimal("1e-30"))
