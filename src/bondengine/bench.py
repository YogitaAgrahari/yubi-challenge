"""Reproducible benchmarks: reference-path latency percentiles, NumPy throughput, parity."""
from __future__ import annotations

import json
import os
import platform
import random
import statistics
import time
from datetime import date, timedelta
from decimal import Decimal

import numpy as np

from .bond import Bond
from .daycount import DayCount
from .fast import BondBook, dirty_from_yield, risk_bump, yield_from_dirty
from .pricing import price_from_yield, yield_from_price
from .schedule import build_schedule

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


def _lat(fn, args_list, setup=None) -> dict[str, float]:
    """Per-call latency percentiles; ``setup`` runs before each call, outside the timer."""
    ns = []
    for a in args_list:
        if setup is not None:
            setup()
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
    return _runs(fn, repeats)["median"]


def _runs(fn, repeats: int) -> dict:
    """Repeat a timing: median, interquartile range and min-max (seconds), plus the raw runs."""
    ts = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t0)
    q1, _, q3 = statistics.quantiles(ts, n=4, method="inclusive")
    return {"median": statistics.median(ts), "q1": q1, "q3": q3, "min": min(ts), "max": max(ts),
            "runs": len(ts), "samples": ts}


def book_build(n_positions: int = 20_000, n_terms: int = 2_000) -> dict:
    """Term sheet -> BondBook for a book with repeated term sheets (many positions per bond):
    uncached schedule builder vs the term-sheet-keyed cache (starting empty)."""
    terms = random_book(n_terms, seed=SEED + 1)
    rng = random.Random(SEED + 2)
    pos = [terms[rng.randrange(n_terms)] for _ in range(n_positions)]
    settles = [s for _, s, _ in pos]

    def kw(b: Bond) -> dict:
        return dict(issue=b.issue, maturity=b.maturity, coupon=b.coupon, freq=b.freq,
                    day_count=b.day_count, long_first_stub=b.long_first_stub)

    t0 = time.perf_counter()
    for b, _, _ in pos:                                    # what every position cost before
        build_schedule.__wrapped__(b.issue, b.maturity, b.freq, eom=b.eom,
                                   long_first_stub=b.long_first_stub, calendar=b.calendar, bdc=b.bdc)
    t_sched_uncached = time.perf_counter() - t0
    build_schedule.cache_clear()
    t0 = time.perf_counter()
    bonds = [Bond(**kw(b)) for b, _, _ in pos]            # schedule via cache (misses included)
    t_bonds_cached = time.perf_counter() - t0
    t0 = time.perf_counter()
    BondBook.from_bonds(bonds, settles)                     # Decimal flow extraction
    t_flows = time.perf_counter() - t0
    info = build_schedule.cache_info()
    return {"positions": n_positions, "term_sheets": n_terms,
            "uncached_bonds_per_sec": n_positions / (t_sched_uncached + t_flows),
            "cached_bonds_per_sec": n_positions / (t_bonds_cached + t_flows),
            "schedule_only_uncached_per_sec": n_positions / t_sched_uncached,
            "flows_only_per_sec": n_positions / t_flows,
            "cache_hits": info.hits, "cache_misses": info.misses}


def run_benchmarks(quick: bool = False) -> dict:
    n_ref = 1500 if quick else 4000
    n_kernel = 1_000_000
    sample = random_book(n_ref)

    # 1) Reference path latency. "cold" = construct the Bond (schedule built from scratch: the
    #    schedule cache is cleared before every call, outside the timer) and price; "warm" reuses it.
    def cold_price(b: Bond, s, y):
        return price_from_yield(Bond(issue=b.issue, maturity=b.maturity, coupon=b.coupon, freq=b.freq,
                                     day_count=b.day_count, long_first_stub=b.long_first_stub), s, y)
    cold = _lat(cold_price, sample, setup=build_schedule.cache_clear)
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
    reps = 3 if quick else 9
    st_price = _runs(lambda: dirty_from_yield(big, yy), reps)
    target = dirty_from_yield(big, yy)
    st_solve = _runs(lambda: yield_from_dirty(big, target), 3 if quick else 5)
    st_risk = _runs(lambda: risk_bump(big, yy), reps)
    t_price, t_solve, t_risk = st_price["median"], st_solve["median"], st_risk["median"]
    solved_big = yield_from_dirty(big, target)
    kernel = {
        "bonds": n_kernel,
        "price_seconds": t_price, "price_bonds_per_sec": n_kernel / t_price,
        "yield_solve_seconds": t_solve, "yield_solve_bonds_per_sec": n_kernel / t_solve,
        "risk_bump_seconds": t_risk,
        "timing_stats_seconds": {"price": st_price, "yield_solve": st_solve, "risk_bump": st_risk},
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
        "book_build": book_build(),
    }


def _ms(sec: float) -> str:
    return f"{sec * 1000:.0f} ms" if sec < 1 else f"{sec:.2f} s"


def to_markdown(r: dict) -> str:
    e, c, w, s, k, p = (r["environment"], r["reference_decimal_price_cold"],
                        r["reference_decimal_price_warm"], r["reference_decimal_yield_solve_warm"],
                        r["kernel_1m"], r["parity"])
    bb = r["book_build"]
    return "\n".join([
        f"Environment: Python {e['python']}, NumPy {e['numpy']}, {e['cpu']} ({e['cpu_count']} cores), seed {e['seed']}",
        "", "| Path | p50 | p95 | p99 |", "|---|---|---|---|",
        f"| Decimal price, cold (schedule built) | {c['p50_us']:.0f} us | {c['p95_us']:.0f} us | {c['p99_us']:.0f} us |",
        f"| Decimal price, warm | {w['p50_us']:.0f} us | {w['p95_us']:.0f} us | {w['p99_us']:.0f} us |",
        f"| Decimal yield solve, warm | {s['p50_us']:.0f} us | {s['p95_us']:.0f} us | {s['p99_us']:.0f} us |",
        "",
        "| NumPy kernel, 1M bonds | median | IQR | min-max | runs |", "|---|---|---|---|---|",
        *[f"| {name} | {_ms(st['median'])} | {_ms(st['q1'])}-{_ms(st['q3'])} | {_ms(st['min'])}-{_ms(st['max'])} | {st['runs']} |"
          for name, st in (("price", k["timing_stats_seconds"]["price"]),
                           ("yield solve", k["timing_stats_seconds"]["yield_solve"]),
                           ("bump risk (DV01, duration, convexity)", k["timing_stats_seconds"]["risk_bump"]))],
        "",
        f"Median throughput: price {k['price_bonds_per_sec']/1e6:.1f}M bonds/s, "
        f"yield solve {k['yield_solve_bonds_per_sec']/1e6:.2f}M/s; speedup vs Decimal {r['fast_path_speedup_vs_reference']:.0f}x.",
        f"Parity on {p['bonds']} real bonds: max |dP| = {p['max_abs_price_diff']:.2e}, "
        f"post-solve |dP| = {p['max_abs_repriced_diff_after_yield_solve']:.2e}, "
        f"max yield error (1M solve) = {k['max_abs_yield_error_after_solve']:.1e}.",
        f"Book build, {bb['positions']:,} positions over {bb['term_sheets']:,} term sheets: "
        f"{bb['uncached_bonds_per_sec']:,.0f}/s uncached -> {bb['cached_bonds_per_sec']:,.0f}/s with the schedule cache "
        f"({bb['cached_bonds_per_sec'] / bb['uncached_bonds_per_sec']:.1f}x; schedule alone {bb['schedule_only_uncached_per_sec']:,.0f}/s, "
        f"Decimal flows {bb['flows_only_per_sec']:,.0f}/s).",
    ])


if __name__ == "__main__":
    res = run_benchmarks()
    print(json.dumps(res, indent=2))
    print(to_markdown(res))
