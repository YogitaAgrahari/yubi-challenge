"""Reproducible benchmarks: reference-path latency percentiles, NumPy throughput, parity."""
from __future__ import annotations

import json
import os
import platform
import random
import time
from datetime import date, timedelta
from decimal import Decimal

import numpy as np

from .bond import Bond
from .daycount import DayCount
from .fast import BondBook, dirty_from_yield, risk_bump, yield_from_dirty
from .pricing import price_from_yield, yield_from_price

SEED = 2026


def random_book(n: int, seed: int = SEED) -> list[tuple[Bond, date, Decimal]]:
    """Seeded random bonds (stubs, all day counts/frequencies, 0-12% coupons) + yields."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        issue = date(2012, 1, 1) + timedelta(days=rng.randrange(365 * 13))
        tenor = rng.randrange(400, 365 * 30)
        bond = Bond(issue=issue, maturity=issue + timedelta(days=tenor),
                    coupon=Decimal(rng.randrange(0, 1201)) / 10000,
                    freq=rng.choice([1, 2, 4, 12]), day_count=rng.choice(list(DayCount)),
                    long_first_stub=rng.random() < 0.2)
        settle = issue + timedelta(days=rng.randrange(tenor - 1))
        out.append((bond, settle, Decimal(rng.randrange(100, 1500)) / 10000))
    return out


def _pct(xs: list[int], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] / 1000.0   # ns -> microseconds


def _lat(fn, args_list) -> dict[str, float]:
    ns = []
    for a in args_list:
        t0 = time.perf_counter_ns()
        fn(*a)
        ns.append(time.perf_counter_ns() - t0)
    return {"p50_us": _pct(ns, 0.50), "p95_us": _pct(ns, 0.95), "p99_us": _pct(ns, 0.99),
            "mean_us": sum(ns) / len(ns) / 1000.0, "calls": len(ns)}


def _cpu() -> str:
    try:
        with open("/proc/cpuinfo") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _best(fn, repeats: int) -> float:
    ts = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t0)
    return sorted(ts)[len(ts) // 2]          # median


def run_benchmarks(quick: bool = False) -> dict:
    n_ref = 1500 if quick else 4000
    n_kernel = 1_000_000
    sample = random_book(n_ref)

    # 1) Reference path latency. "cold" includes building the schedule; "warm" reuses it.
    cold_args = [(Bond(issue=b.issue, maturity=b.maturity, coupon=b.coupon, freq=b.freq,
                       day_count=b.day_count, long_first_stub=b.long_first_stub), s, y)
                 for b, s, y in sample]
    cold = _lat(price_from_yield, cold_args)
    warm = _lat(price_from_yield, [(b, s, y) for b, s, y in sample])
    prices = [price_from_yield(b, s, y).clean for b, s, y in sample[:1000]]
    solve = _lat(yield_from_price, [(b, s, p) for (b, s, _), p in zip(sample[:1000], prices)])

    # 2) Parity: Decimal reference vs NumPy fast path on real (stub-bearing) bonds.
    bonds, settles, ys = zip(*sample)
    t0 = time.perf_counter()
    book = BondBook.from_bonds(bonds, settles)
    build_s = time.perf_counter() - t0
    y_arr = np.array([float(y) for y in ys])
    fast_p = dirty_from_yield(book, y_arr)
    ref_p = np.array([float(price_from_yield(b, s, y).dirty) for b, s, y in sample])
    solved = yield_from_dirty(book, ref_p)
    parity = {
        "bonds": len(sample),
        "max_abs_price_diff": float(np.max(np.abs(fast_p - ref_p))),
        "max_abs_repriced_diff_after_yield_solve": float(np.max(np.abs(dirty_from_yield(book, solved) - ref_p))),
        "yield_solver_nan_count": int(np.isnan(solved).sum()),
    }

    # 3) Kernel throughput on a synthetic 1M-bond book (structure arrays, no dates).
    rng = np.random.default_rng(SEED)
    freq = rng.choice([1.0, 2.0, 4.0, 12.0], n_kernel)
    big = BondBook(freq=freq, m=rng.integers(1, 120, n_kernel).astype(float),
                   c_first=np.full(n_kernel, 3.0), c_reg=100 * rng.uniform(0, 0.12, n_kernel) / freq,
                   redemption=np.full(n_kernel, 100.0), w=rng.uniform(0.05, 1.0, n_kernel),
                   accrued=np.zeros(n_kernel))
    big.c_first[:] = big.c_reg
    yy = rng.uniform(0.0, 0.15, n_kernel)
    reps = 3 if quick else 7
    t_price = _best(lambda: dirty_from_yield(big, yy), reps)
    target = dirty_from_yield(big, yy)
    t_solve = _best(lambda: yield_from_dirty(big, target), 2 if quick else 3)
    t_risk = _best(lambda: risk_bump(big, yy), reps)
    solved_big = yield_from_dirty(big, target)
    kernel = {
        "bonds": n_kernel,
        "price_seconds": t_price, "price_bonds_per_sec": n_kernel / t_price,
        "yield_solve_seconds": t_solve, "yield_solve_bonds_per_sec": n_kernel / t_solve,
        "risk_bump_seconds": t_risk,
        "max_abs_yield_error_after_solve": float(np.nanmax(np.abs(solved_big - yy))),
    }
    ref_rate = 1e6 / warm["mean_us"]
    return {
        "environment": {"python": platform.python_version(), "numpy": np.__version__,
                        "cpu": _cpu(), "cpu_count": os.cpu_count(), "platform": platform.platform(),
                        "seed": SEED, "note": "single process, single thread, float64 NumPy"},
        "reference_decimal_price_cold": cold, "reference_decimal_price_warm": warm,
        "reference_decimal_yield_solve_warm": solve,
        "reference_bonds_per_sec_warm": ref_rate,
        "fast_path_speedup_vs_reference": kernel["price_bonds_per_sec"] / ref_rate,
        "book_build_bonds_per_sec": len(sample) / build_s,
        "parity": parity, "kernel_1m": kernel,
    }


def to_markdown(r: dict) -> str:
    e, c, w, s, k, p = (r["environment"], r["reference_decimal_price_cold"],
                        r["reference_decimal_price_warm"], r["reference_decimal_yield_solve_warm"],
                        r["kernel_1m"], r["parity"])
    return "\n".join([
        f"Environment: Python {e['python']}, NumPy {e['numpy']}, {e['cpu']} ({e['cpu_count']} cores), seed {e['seed']}",
        "", "| Path | p50 | p95 | p99 |", "|---|---|---|---|",
        f"| Decimal price, cold (schedule built) | {c['p50_us']:.0f} us | {c['p95_us']:.0f} us | {c['p99_us']:.0f} us |",
        f"| Decimal price, warm | {w['p50_us']:.0f} us | {w['p95_us']:.0f} us | {w['p99_us']:.0f} us |",
        f"| Decimal yield solve, warm | {s['p50_us']:.0f} us | {s['p95_us']:.0f} us | {s['p99_us']:.0f} us |",
        "",
        f"NumPy kernel, 1M bonds: price {k['price_seconds']*1000:.0f} ms ({k['price_bonds_per_sec']/1e6:.1f}M bonds/s), "
        f"yield solve {k['yield_solve_seconds']:.2f} s ({k['yield_solve_bonds_per_sec']/1e6:.2f}M/s), "
        f"bump risk {k['risk_bump_seconds']*1000:.0f} ms; speedup vs Decimal {r['fast_path_speedup_vs_reference']:.0f}x.",
        f"Parity on {p['bonds']} real bonds: max |dP| = {p['max_abs_price_diff']:.2e}, "
        f"post-solve |dP| = {p['max_abs_repriced_diff_after_yield_solve']:.2e}, "
        f"max yield error (1M solve) = {k['max_abs_yield_error_after_solve']:.1e}.",
    ])


if __name__ == "__main__":
    res = run_benchmarks()
    print(json.dumps(res, indent=2))
    print(to_markdown(res))
