"""Price elasticity of demand.

Assumption (stated, because the brief does not define it): order demand follows a
constant-elasticity (log-log) model  q = A * p^eps  with eps < 0, estimated by OLS on
(ln p, ln q) from observed (price, quantity) orders.  This is distinct from the *price-yield*
elasticity of a bond, which is reported by the pricer (``yield_elasticity``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import Callable, Sequence

import numpy as np


@dataclass(frozen=True)
class ElasticityFit:
    elasticity: float
    intercept: float
    std_err: float
    ci_low: float
    ci_high: float
    r_squared: float
    n: int

    @property
    def regime(self) -> str:
        return "elastic (|e|>1)" if abs(self.elasticity) > 1 else "inelastic (|e|<1)"


def t_quantile(p: float, dof: int) -> float:
    """Student-t quantile via the Hill/Cornish-Fisher expansion (error < 2e-4 for dof >= 8)."""
    z = NormalDist().inv_cdf(p)
    g1 = (z**3 + z) / 4
    g2 = (5 * z**5 + 16 * z**3 + 3 * z) / 96
    g3 = (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / 384
    return z + g1 / dof + g2 / dof**2 + g3 / dof**3


def estimate_elasticity(prices: Sequence[float], quantities: Sequence[float],
                        confidence: float = 0.95) -> ElasticityFit:
    p = np.asarray(prices, dtype=float)
    q = np.asarray(quantities, dtype=float)
    if p.shape != q.shape or p.ndim != 1:
        raise ValueError("prices and quantities must be 1-D arrays of equal length")
    if p.size < 4:
        raise ValueError("need at least 4 observations")
    if np.any(p <= 0) or np.any(q <= 0):
        raise ValueError("prices and quantities must be strictly positive")
    x, y = np.log(p), np.log(q)
    if np.ptp(x) == 0:
        raise ValueError("prices have no variation: elasticity is not identified")
    xm, ym = x.mean(), y.mean()
    sxx = float(((x - xm) ** 2).sum())
    slope = float(((x - xm) * (y - ym)).sum() / sxx)
    intercept = float(ym - slope * xm)
    resid = y - (intercept + slope * x)
    dof = p.size - 2
    sse = float((resid**2).sum())
    se = math.sqrt(sse / dof / sxx)
    tcrit = t_quantile(0.5 + confidence / 2, dof)
    sst = float(((y - ym) ** 2).sum())
    r2 = 1.0 - sse / sst if sst > 0 else 1.0
    return ElasticityFit(slope, intercept, se, slope - tcrit * se, slope + tcrit * se, r2, int(p.size))


def point_elasticity(demand: Callable[[float], float], price: float, h: float = 1e-6) -> float:
    """d ln q / d ln p at ``price`` for any demand curve (central difference in log space)."""
    up, dn = price * math.exp(h), price * math.exp(-h)
    return (math.log(demand(up)) - math.log(demand(dn))) / (2 * h)


def revenue_change_pct(elasticity: float, price_change_pct: float) -> float:
    """Exact % change in revenue p*q for a % price change under constant elasticity."""
    r = 1 + price_change_pct / 100.0
    return (r ** (1 + elasticity) - 1) * 100.0


def markup_price(marginal_cost: float, elasticity: float) -> float:
    """Profit-maximising price p = c * e / (1 + e); only defined for elastic demand (e < -1)."""
    if elasticity >= -1:
        raise ValueError("profit-maximising price exists only for elastic demand (e < -1)")
    return marginal_cost * elasticity / (1 + elasticity)
