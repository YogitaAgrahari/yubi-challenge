"""Reference (exact ``Decimal``) bond pricer, yield solver and risk measures.

Street convention: with ``u = y/f`` and ``v = 1/(1+u)``, a bond with ``n`` remaining periods
has dirty price

    P(y) = sum_{j=0}^{n-1} a_j * v^(w + j)

where ``a_j`` are the cash flows (coupon, plus redemption on the last), and ``w`` is the
fraction of the *current* period left, measured by the bond's own day count over the
reference period:  w = days(settle, next_coupon) / days(ref_start, ref_end).
Settling exactly on a coupon date gives w = 1 (coupon already paid, accrued = 0), which is
what makes "yield == coupon  =>  price == 100" an exact invariant for every day count.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext

from .bond import Bond, to_decimal
from .daycount import DayCount, days_between, year_fraction
from .solver import safeguarded_newton

# One explicit, fixed context => identical results on every machine / thread / run.
CTX = Context(prec=50, rounding=ROUND_HALF_EVEN, Emin=-999999, Emax=999999)
ONE = Decimal(1)
BP = Decimal("0.0001")


@dataclass(frozen=True)
class RemainingFlows:
    w: Decimal                 # exponent of the first remaining cash flow (in periods)
    n: int                     # number of remaining cash flows
    c_first: Decimal           # first remaining coupon (differs from regular only in a stub)
    c_regular: Decimal
    redemption: Decimal
    accrued: Decimal           # accrued interest per 100 face at settlement
    freq: int
    pay_dates: tuple[date, ...]

    def amounts(self) -> list[Decimal]:
        a = [self.c_first] + [self.c_regular] * (self.n - 1)
        a[-1] += self.redemption
        return a


@dataclass(frozen=True)
class PriceResult:
    ytm: Decimal
    clean: Decimal
    dirty: Decimal
    accrued: Decimal
    macaulay: Decimal          # years
    modified: Decimal          # years
    convexity: Decimal         # years^2, d2P/dy2 / P
    dv01: Decimal              # price change per 1bp, per 100 face
    yield_elasticity: Decimal  # -(dP/P)/(dy/y) = modified * y

    def quantized(self, places: int = 6) -> dict[str, str]:
        q = Decimal(1).scaleb(-places)
        with localcontext(CTX):
            return {k: str(getattr(self, k).quantize(q, rounding=ROUND_HALF_EVEN))
                    for k in self.__dataclass_fields__}


def remaining_flows(bond: Bond, settle: date) -> RemainingFlows:
    """Cash flows after ``settle`` plus the fractional-period exponent and accrued interest."""
    if settle < bond.issue:
        raise ValueError("settlement before issue date")
    if settle >= bond.maturity:
        raise ValueError("settlement must be before maturity")
    with localcontext(CTX):
        periods = bond.periods
        idx = next(i for i, p in enumerate(periods) if p.end > settle)
        p = periods[idx]
        dc = bond.day_count
        ref_days = Decimal(days_between(dc, p.ref_start, p.ref_end))
        reg = bond.regular_coupon
        c_first = reg * Decimal(days_between(dc, p.start, p.end)) / ref_days if p.is_stub else reg
        w = Decimal(days_between(dc, settle, p.end)) / ref_days
        if dc is DayCount.ACT_ACT_ICMA:
            accrued = reg * Decimal(days_between(dc, p.start, settle)) / ref_days
        else:
            accrued = Decimal(100) * bond.coupon * year_fraction(dc, p.start, settle)
        return RemainingFlows(w=w, n=len(periods) - idx, c_first=c_first, c_regular=reg,
                              redemption=bond.redemption, accrued=accrued, freq=bond.freq,
                              pay_dates=tuple(q.pay_date for q in periods[idx:]))


def _terms(fl: RemainingFlows, y: Decimal) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Return (P, D1, D2, v) with D1 = sum a t v^t and D2 = sum a t (t+1) v^t, t = w + j."""
    f = Decimal(fl.freq)
    base = ONE + y / f
    if base <= 0:
        raise ValueError("yield must satisfy 1 + y/freq > 0")
    v = ONE / base
    vt = v ** fl.w
    p = d1 = d2 = Decimal(0)
    t = fl.w
    for a in fl.amounts():
        term = a * vt
        p += term
        d1 += term * t
        d2 += term * t * (t + 1)
        vt *= v
        t += 1
    return p, d1, d2, v


def _analytics(fl: RemainingFlows, y: Decimal) -> PriceResult:
    f = Decimal(fl.freq)
    p, d1, d2, v = _terms(fl, y)
    macaulay = d1 / (f * p)
    modified = macaulay * v
    convexity = v * v * d2 / (f * f * p)
    return PriceResult(ytm=y, clean=p - fl.accrued, dirty=p, accrued=fl.accrued,
                       macaulay=macaulay, modified=modified, convexity=convexity,
                       dv01=modified * p * BP, yield_elasticity=modified * y)


def price_from_yield(bond: Bond, settle: date, ytm) -> PriceResult:
    """Price and risk at a given yield (annual rate as a fraction, compounded ``freq`` times)."""
    y = to_decimal(ytm)
    with localcontext(CTX):
        return _analytics(remaining_flows(bond, settle), y)


def yield_from_price(bond: Bond, settle: date, price, kind: str = "clean") -> PriceResult:
    """Solve the yield for a clean (default) or dirty price, then return full analytics."""
    if kind not in ("clean", "dirty"):
        raise ValueError("kind must be 'clean' or 'dirty'")
    with localcontext(CTX):
        fl = remaining_flows(bond, settle)
        target = to_decimal(price) + (fl.accrued if kind == "clean" else 0)
        if target <= 0:
            raise ValueError("dirty price must be positive")
        if fl.n == 1 and fl.w == 0:
            # e.g. 30/360 US counts 30 Mar -> 31 Mar as zero days: price is flat in y.
            raise ValueError("yield is not identifiable: zero day-count time remains to maturity")
        f = Decimal(fl.freq)

        def fn(y: Decimal) -> tuple[Decimal, Decimal]:
            p, d1, _, v = _terms(fl, y)
            return p - target, -(v / f) * d1

        lo = -f * (1 - Decimal("1e-15"))
        if fn(lo)[0] <= 0:
            raise ValueError("price is not attainable for any yield > -freq")
        hi = Decimal(1)
        for _ in range(60):
            if fn(hi)[0] <= 0:
                break
            hi *= 2
        else:
            raise ValueError("price too low: no yield found")
        x0 = bond.coupon if bond.coupon > 0 else Decimal("0.05")
        y = safeguarded_newton(fn, lo, hi, x0, tol=Decimal("1e-30"))
        return _analytics(fl, y)


def price_bond(bond: Bond, settle: date, quote_type: str, value) -> PriceResult:
    """Uniform entry point: ``quote_type`` in {'ytm', 'clean', 'dirty'}."""
    if quote_type == "ytm":
        return price_from_yield(bond, settle, value)
    return yield_from_price(bond, settle, value, kind=quote_type)
