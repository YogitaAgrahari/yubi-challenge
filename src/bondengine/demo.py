"""End-to-end demo on bundled sample data.  This is what ``make run`` executes."""
from __future__ import annotations

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from .batch import price_csv
from .bench import run_benchmarks, to_markdown
from .bond import Bond
from .businessdays import BusinessDayConvention
from .curve import ZeroCurve, price_with_curve, z_spread_from_price
from .daycount import DayCount
from .demand import estimate_elasticity, revenue_change_pct
from .pricing import price_from_yield, yield_from_price

ROOT = Path(__file__).resolve().parents[2]
D = Decimal


def _section(title: str) -> None:
    print(f"\n=== {title} " + "=" * max(3, 74 - len(title)))


def _known_answers() -> bool:
    _section("1. Known-answer check vs published Microsoft Excel documentation values")
    ok = True
    b = Bond(issue=date(2007, 11, 15), maturity=date(2017, 11, 15), coupon="0.0575", freq=2)
    r = price_from_yield(b, date(2008, 2, 15), "0.065")
    ok &= round(r.clean, 8) == D("94.63436162")
    print(f"  PRICE    5.75% 2017, y=6.5%       engine {round(r.clean, 8)}   Excel 94.63436162")
    b2 = Bond(issue=date(2007, 11, 15), maturity=date(2016, 11, 15), coupon="0.0575", freq=2)
    r2 = yield_from_price(b2, date(2008, 2, 15), "95.04287")
    ok &= abs(r2.ytm - D("0.065")) < D("1e-7")
    print(f"  YIELD    price 95.04287           engine {round(r2.ytm, 8)}   Excel 0.065")
    b3 = Bond(issue=date(2007, 7, 1), maturity=date(2016, 1, 1), coupon="0.08", freq=2,
              day_count=DayCount.ACT_ACT_ICMA)
    r3 = price_from_yield(b3, date(2008, 1, 1), "0.09")
    ok &= round(r3.macaulay, 6) == D("5.993775") and round(r3.modified, 5) == D("5.73567")
    print(f"  DURATION / MDURATION            engine {round(r3.macaulay, 6)} / {round(r3.modified, 5)}   Excel 5.993775 / 5.73567")
    print("  RESULT:", "PASS" if ok else "FAIL")
    return bool(ok)


def run(out_dir: str = "out", quick: bool = False) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ok = _known_answers()

    _section("2. Batch pricing: data/sample_bonds.csv -> out/prices.csv")
    rows = price_csv(ROOT / "data" / "sample_bonds.csv", out / "prices.csv")
    print(f"  {'id':<30}{'clean':>14}{'ytm %':>12}{'xirr %':>12}{'mod.dur':>10}{'dv01':>10}")
    for r in rows:
        if r["error"]:
            print(f"  {r['id']:<30} REJECTED: {r['error']}")
        else:
            xr = f"{float(r['xirr_pct']):>12.6f}" if r["xirr_pct"] else f"{'-':>12}"
            print(f"  {r['id']:<30}{float(r['clean']):>14.6f}{float(r['ytm_pct']):>12.6f}{xr}"
                  f"{float(r['modified']):>10.4f}{float(r['dv01']):>10.5f}")

    _section("3. Market-data pricing: zero curve + z-spread (data/sample_curve.csv)")
    with open(ROOT / "data" / "sample_curve.csv", newline="") as fh:
        pts = [(date.fromisoformat(r["date"]), D(r["zero_rate_pct"]) / 100) for r in csv.DictReader(fh)]
    val = date(2026, 12, 7)
    curve = ZeroCurve(val, [p[0] for p in pts], [p[1] for p in pts])
    bond = Bond(issue=date(2023, 6, 15), maturity=date(2033, 6, 15), coupon="0.0718", freq=2,
                bdc=BusinessDayConvention.MODIFIED_FOLLOWING)
    cp = price_with_curve(bond, val, curve)
    zs = z_spread_from_price(bond, val, curve, D("97.50"))
    print(f"  7.18% 2033 on curve: clean {round(cp.clean, 6)}  | z-spread to reprice 97.50: "
          f"{round(zs.z_spread * 10000, 4)} bp")

    _section("4. Price elasticity of demand (log-log OLS, data/sample_orders.csv)")
    with open(ROOT / "data" / "sample_orders.csv", newline="") as fh:
        data = [(float(r["price"]), float(r["quantity"])) for r in csv.DictReader(fh)]
    fit = estimate_elasticity([d[0] for d in data], [d[1] for d in data])
    print(f"  elasticity = {fit.elasticity:.3f}  (95% CI {fit.ci_low:.3f} .. {fit.ci_high:.3f}, "
          f"R2 {fit.r_squared:.3f}, n={fit.n})  -> {fit.regime}")
    print(f"  a +1% price rise changes revenue by {revenue_change_pct(fit.elasticity, 1.0):+.3f}%")

    _section("5. Benchmarks (seeded, reproducible)")
    res = run_benchmarks(quick=quick)
    (out / "benchmarks.json").write_text(json.dumps(res, indent=2))
    md = to_markdown(res)
    (out / "benchmarks.md").write_text(md + "\n")
    print("  " + md.replace("\n", "\n  "))
    par = res["parity"]
    ok &= par["max_abs_price_diff"] <= 1e-9 and par["yield_solver_nan_count"] == 0
    print("  parity contract |dP| <= 1e-9:", "PASS" if par["max_abs_price_diff"] <= 1e-9 else "FAIL")
    print(f"\nArtifacts written to {out}/ (prices.csv, benchmarks.json, benchmarks.md)")
    print("DEMO RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1
