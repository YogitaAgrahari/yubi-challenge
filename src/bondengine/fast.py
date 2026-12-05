"""Vectorised NumPy fast path (float64) for repricing large books.

Each bond is reduced once (Decimal reference path) to a handful of numbers; the hot loop then
prices any number of bonds against any yields with a closed-form geometric series:

    P = v^w * ( c_first + c_reg * A(m, u) + R * v^m ),   A = (1 - v^m) / u,   v = (1+u)^-1,
    u = y/f,  m = n - 1.

``log1p``/``expm1`` keep this accurate for tiny u; the u == 0 limit (A = m) is handled
explicitly.  The reference path remains the source of truth; parity is tested to 1e-9.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

import numpy as np

from .bond import Bond
from .pricing import remaining_flows


@dataclass(frozen=True)
class BondBook:
    freq: np.ndarray
    m: np.ndarray          # n - 1 remaining periods after the first
    c_first: np.ndarray
    c_reg: np.ndarray
    redemption: np.ndarray
    w: np.ndarray
    accrued: np.ndarray

    def __len__(self) -> int:
        return int(self.freq.shape[0])

    def take(self, sel: np.ndarray) -> "BondBook":
        """Sub-book selected by an index array or boolean mask."""
        return BondBook(*(getattr(self, f)[sel] for f in self.__dataclass_fields__))

    @classmethod
    def from_bonds(cls, bonds: Sequence[Bond], settles: Sequence[date]) -> "BondBook":
        rows = []
        for b, s in zip(bonds, settles, strict=True):
            fl = remaining_flows(b, s)
            rows.append((fl.freq, fl.n - 1, fl.c_first, fl.c_regular, fl.redemption, fl.w, fl.accrued))
        a = np.array([[float(x) for x in r] for r in rows], dtype=np.float64).reshape(-1, 7)
        return cls(*(np.ascontiguousarray(a[:, i]) for i in range(7)))


def dirty_from_yield(book: BondBook, y: np.ndarray) -> np.ndarray:
    """Dirty price per bond; NaN where 1 + y/f <= 0."""
    with np.errstate(all="ignore"):
        u = y / book.freq
        ln1 = np.log1p(u)
        vw = np.exp(-book.w * ln1)
        vm = np.exp(-book.m * ln1)
        tiny = np.abs(u) < 1e-14
        annuity = np.where(tiny, book.m, -np.expm1(-book.m * ln1) / np.where(tiny, 1.0, u))
        p = vw * (book.c_first + book.c_reg * annuity + book.redemption * vm)
    return np.where(u > -1.0, p, np.nan)


def clean_from_yield(book: BondBook, y: np.ndarray) -> np.ndarray:
    return dirty_from_yield(book, y) - book.accrued


def yield_from_dirty(book: BondBook, dirty: np.ndarray, *, tol: float = 1e-12,
                     max_iter: int = 100) -> np.ndarray:
    """Vectorised bracketed Newton on ln P (central-difference slope) with bisection safeguard.

    Newton is run on ``g(y) = ln P(y) - ln target``, not on the price itself: for long, convex
    bonds price-space Newton overshoots to y ~ -0.8 (astronomical prices) and then crawls back
    linearly, whereas ln P is almost linear in y.  ``tol`` is a relative price tolerance.
    Returns NaN for prices that are not attainable for any yield > -freq (or are <= 0).
    """
    dirty = np.asarray(dirty, dtype=np.float64)
    # Lower bracket: keep the largest discount term below ~e^600 so float64 never overflows
    # (an earlier 1e-9 margin overflowed long zero-coupon bonds: 0 * inf = NaN).
    # floor 1e-12: float64 cannot resolve 1+u much closer to 0 than that anyway.
    lo = book.freq * (-1.0 + np.maximum(np.exp(-600.0 / (book.m + book.w + 1.0)), 1e-12))
    hi = np.full_like(lo, 2.0)
    valid = ((dirty_from_yield(book, lo) - dirty) > 0) & (dirty > 0)
    for _ in range(40):
        need = valid & ((dirty_from_yield(book, hi) - dirty) > 0)
        if not need.any():
            break
        hi = np.where(need, hi * 2.0, hi)
    valid &= (dirty_from_yield(book, hi) - dirty) <= 0
    ln_t = np.log(np.where(valid, dirty, 1.0))

    out = np.full(len(book), np.nan)
    idx = np.flatnonzero(valid)                       # active set: shrinks as bonds converge
    if idx.size == 0:
        return out
    sub, lo, hi, ln_t = book.take(idx), lo[idx], hi[idx], ln_t[idx]
    y = np.clip(np.where(sub.c_reg > 0, sub.c_reg * sub.freq / 100.0, 0.05), lo + 1e-9, hi - 1e-9)

    def g_of(y: np.ndarray) -> np.ndarray:
        with np.errstate(all="ignore"):
            return np.log(dirty_from_yield(sub, y)) - ln_t

    h = 1e-6
    for _ in range(max_iter):
        g = g_of(y)
        lo = np.where(g > 0, y, lo)
        hi = np.where(g <= 0, y, hi)
        done = np.abs(g) <= tol
        if done.any():
            out[idx[done]] = y[done]
            keep = ~done
            if not keep.any():
                return out
            idx, sub, y, lo, hi, ln_t, g = (a[keep] if a is not sub else sub.take(keep)
                                            for a in (idx, sub, y, lo, hi, ln_t, g))
        slope = (g_of(y + h) - g_of(y - h)) / (2 * h)
        with np.errstate(all="ignore"):
            y_new = y - g / slope
        bad = ~np.isfinite(y_new) | (y_new <= lo) | (y_new >= hi)
        y = np.where(bad, 0.5 * (lo + hi), y_new)
    return out                                        # bonds still in `idx` did not converge: NaN


def risk_bump(book: BondBook, y: np.ndarray, bump: float = 1e-4) -> dict[str, np.ndarray]:
    """Bump-and-reprice DV01, modified duration, convexity (central differences)."""
    p0 = dirty_from_yield(book, y)
    up, dn = dirty_from_yield(book, y + bump), dirty_from_yield(book, y - bump)
    return {
        "dv01": (dn - up) / 2.0,
        "modified": (dn - up) / (2.0 * bump * p0),
        "convexity": (up + dn - 2.0 * p0) / (bump * bump * p0),
    }
