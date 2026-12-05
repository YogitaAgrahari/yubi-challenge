"""Bracketed Newton-bisection root finder (works on ``Decimal`` or ``float``)."""
from __future__ import annotations

from decimal import Decimal
from typing import Callable, TypeVar

N = TypeVar("N", Decimal, float)


def safeguarded_newton(fn: Callable[[N], tuple[N, N]], lo: N, hi: N, x0: N, *, tol: N,
                       max_iter: int = 400) -> N:
    """Root of a strictly *decreasing* ``g`` with ``g(lo) > 0 > g(hi)``.

    ``fn(x)`` returns ``(g(x), g'(x))``.  A Newton step is taken when it stays inside the
    current bracket, otherwise the bracket is bisected, so convergence is guaranteed
    (at worst linear) and quadratic in the well-behaved case.
    """
    x = x0 if lo < x0 < hi else (lo + hi) / 2
    for _ in range(max_iter):
        g, dg = fn(x)
        if g == 0:
            return x
        if g > 0:
            lo = x
        else:
            hi = x
        x_new = x - g / dg if dg != 0 else lo
        if not (lo < x_new < hi):
            x_new = (lo + hi) / 2
        if abs(x_new - x) <= tol:
            return x_new
        x = x_new
    raise RuntimeError("root finder did not converge")
