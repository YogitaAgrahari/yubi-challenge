"""Command-line interface:  python -m bondengine {price,batch,demo,bench,serve}"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from .batch import calendar_for, price_csv
from .bond import Bond
from .businessdays import BusinessDayConvention
from .daycount import DayCount
from .pricing import price_bond
from .xirr import xirr_from_dirty


def _cmd_price(a: argparse.Namespace) -> int:
    bond = Bond(issue=date.fromisoformat(a.issue), maturity=date.fromisoformat(a.maturity),
                coupon=Decimal(a.coupon_pct) / 100, freq=a.freq, day_count=DayCount.parse(a.day_count),
                eom=a.eom, long_first_stub=a.long_first_stub, bdc=BusinessDayConvention.parse(a.bdc),
                calendar=calendar_for(a.calendar))
    if a.ytm_pct is not None:
        qt, val = "ytm", Decimal(a.ytm_pct) / 100
    elif a.clean is not None:
        qt, val = "clean", Decimal(a.clean)
    else:
        qt, val = "dirty", Decimal(a.dirty)
    settle = date.fromisoformat(a.settlement)
    res = price_bond(bond, settle, qt, val)
    r = res.quantized(a.places)
    q = Decimal(1).scaleb(-a.places)
    r["ytm_pct"] = str((Decimal(r["ytm"]) * 100).quantize(q))
    xr = xirr_from_dirty(bond, settle, res.dirty)
    r["xirr_pct"] = "" if xr is None else str((xr * 100).quantize(q))
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        for k, v in r.items():
            print(f"{k:>17}: {v}")
    return 0


def _cmd_batch(a: argparse.Namespace) -> int:
    default = date.fromisoformat(a.settle) if a.settle else None
    rows = price_csv(Path(a.input), Path(a.output) if a.output else None, default)
    errors = sum(1 for r in rows if r["error"])
    print(f"priced {len(rows) - errors} bonds, {errors} rejected" + (f" -> {a.output}" if a.output else ""))
    if not a.output:
        for r in rows:
            print(f"{r['id']:<32} clean={r['clean']:>16} ytm%={r['ytm_pct']:>14} {r['error']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bondengine", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("price", help="price one bond from a yield or a price")
    p.add_argument("--issue", required=True)
    p.add_argument("--maturity", required=True)
    p.add_argument("--coupon-pct", required=True, help="annual coupon in percent, e.g. 5.75")
    p.add_argument("--freq", type=int, default=2)
    p.add_argument("--day-count", default="30/360")
    p.add_argument("--settlement", required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--ytm-pct")
    g.add_argument("--clean")
    g.add_argument("--dirty")
    p.add_argument("--eom", action="store_true")
    p.add_argument("--long-first-stub", action="store_true")
    p.add_argument("--bdc", default="ModifiedFollowing")
    p.add_argument("--calendar", default="WEEKENDS", help="holiday calendar: WEEKENDS or IN (Indian sample)")
    p.add_argument("--places", type=int, default=6)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=_cmd_price)

    b = sub.add_parser("batch", help="price a CSV of bonds")
    b.add_argument("input")
    b.add_argument("-o", "--output")
    b.add_argument("--settle", help="default settlement date (YYYY-MM-DD)")
    b.set_defaults(fn=_cmd_batch)

    d = sub.add_parser("demo", help="end-to-end demo on the bundled sample data (what `make run` executes)")
    d.add_argument("--quick", action="store_true", help="shorter benchmark")
    d.add_argument("--out", default="out")
    d.set_defaults(fn=lambda a: __import__("bondengine.demo", fromlist=["run"]).run(a.out, a.quick))

    bn = sub.add_parser("bench", help="run the benchmark suite and print JSON")
    bn.add_argument("--quick", action="store_true")
    bn.set_defaults(fn=lambda a: print(json.dumps(
        __import__("bondengine.bench", fromlist=["run_benchmarks"]).run_benchmarks(a.quick), indent=2)) or 0)

    s = sub.add_parser("serve", help="start the local web calculator")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=lambda a: __import__("bondengine.webui", fromlist=["serve"]).serve(a.host, a.port) or 0)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, RuntimeError, KeyError, ArithmeticError) as exc:  # Decimal("abc") etc.
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
