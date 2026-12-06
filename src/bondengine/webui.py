"""Stdlib web calculator (no extra dependencies):  python -m bondengine serve

GET  /            single-page UI (webui.html)
POST /api/price   one bond: price/yield, risk, cash flows (exact Decimal), price-yield curve
POST /api/speed   NumPy kernel throughput on a synthetic book + Decimal/NumPy parity sample
"""
from __future__ import annotations

import json
import time
from datetime import date
from decimal import Decimal, localcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .batch import calendar_for
from .bench import random_book
from .bond import Bond
from .businessdays import BusinessDayConvention
from .daycount import DayCount
from .fast import BondBook, dirty_from_yield, risk_bump, yield_from_dirty
from .pricing import CTX, price_bond, price_from_yield, remaining_flows
from .xirr import xirr_from_dirty

PAGE = Path(__file__).with_name("webui.html").read_text(encoding="utf-8")
Q6 = Decimal("1e-6")
_TRUE = {"1", "true", "on", "yes", "y", "t"}


def _flag(v) -> bool:
    return str(v).strip().lower() in _TRUE if v is not None else False


def _s(x: Decimal) -> str:
    with localcontext(CTX):
        return str(x.quantize(Q6))


def compute(body: dict) -> dict:
    if not isinstance(body, dict):
        raise TypeError("request body must be a JSON object")
    t0 = time.perf_counter_ns()
    bond = Bond(issue=date.fromisoformat(body["issue"]), maturity=date.fromisoformat(body["maturity"]),
                coupon=Decimal(body["coupon_pct"]) / 100, freq=int(body["freq"]),
                day_count=DayCount.parse(body["day_count"]), eom=_flag(body.get("eom")),
                long_first_stub=_flag(body.get("long_first_stub")),
                bdc=BusinessDayConvention.parse(body.get("bdc") or "ModifiedFollowing"),
                calendar=calendar_for(body.get("calendar")))
    settle = date.fromisoformat(body["settlement"])
    qt = body["quote_type"]
    value = Decimal(body["quote"]) / 100 if qt == "ytm" else Decimal(body["quote"])
    res = price_bond(bond, settle, qt, value)
    elapsed_us = (time.perf_counter_ns() - t0) / 1000

    r = res.quantized(6)
    r["ytm_pct"] = str((Decimal(r["ytm"]) * 100).quantize(Q6))
    r["elapsed_us"] = round(elapsed_us, 1)
    xr = xirr_from_dirty(bond, settle, res.dirty)      # Indian corporate-bond convention
    r["xirr_pct"] = "" if xr is None else str((xr * 100).quantize(Q6))

    # Remaining cash flows, discounted at the solved yield (exact Decimal). Sum of PV == dirty.
    fl = remaining_flows(bond, settle)
    flows, total = [], Decimal(0)
    with localcontext(CTX):
        f = Decimal(fl.freq)
        v = 1 / (1 + res.ytm / f)
        for j, (a, pay) in enumerate(zip(fl.amounts(), fl.pay_dates)):
            t = fl.w + j
            df = v ** t
            total += a * df
            flows.append({"pay_date": pay.isoformat(), "years": _s(t / f), "amount": _s(a),
                          "df": _s(df), "pv": _s(a * df)})
    r["cashflows"] = flows
    r["pv_total"] = _s(total)                     # exact sum, == dirty (rounded PVs need not add up)
    r["periods_left"] = fl.n

    # Price-yield curve +-300bp around the solved yield, via the NumPy kernel (one bond, many yields).
    y0 = float(res.ytm)
    ys = np.linspace(y0 - 0.03, y0 + 0.03, 61)
    ys = ys[1 + ys / bond.freq > 0.02]
    book = BondBook.from_bonds([bond], [settle])
    clean = dirty_from_yield(book, ys) - book.accrued[0]
    ok = np.isfinite(clean)
    r["curve"] = {"yields_pct": (ys[ok] * 100).round(6).tolist(), "clean": clean[ok].round(6).tolist()}
    return r


def speed(body: dict) -> dict:
    """Kernel timings on n synthetic bonds plus parity on real (stub-bearing) bonds."""
    if not isinstance(body, dict):
        raise TypeError("request body must be a JSON object")
    n = int(body.get("n", 100_000))
    if not 1_000 <= n <= 1_000_000:
        raise ValueError("n must be between 1,000 and 1,000,000")
    rng = np.random.default_rng(2026)
    freq = rng.choice([1.0, 2.0, 4.0, 12.0], n)
    c = 100 * rng.uniform(0, 0.12, n) / freq
    book = BondBook(freq=freq, m=rng.integers(1, 120, n).astype(float), c_first=c.copy(), c_reg=c,
                    redemption=np.full(n, 100.0), w=rng.uniform(0.05, 1.0, n), accrued=np.zeros(n))
    y = rng.uniform(0.0, 0.15, n)

    def timed(fn):
        t0 = time.perf_counter()
        out = fn()
        return out, time.perf_counter() - t0

    prices, t_price = timed(lambda: dirty_from_yield(book, y))
    _, t_risk = timed(lambda: risk_bump(book, y))
    solved, t_solve = timed(lambda: yield_from_dirty(book, prices))

    sample = random_book(300)
    t0 = time.perf_counter()
    ref = np.array([float(price_from_yield(b, s, yy).dirty) for b, s, yy in sample])
    t_ref = (time.perf_counter() - t0) / len(sample)
    fast = dirty_from_yield(BondBook.from_bonds(*zip(*[(b, s) for b, s, _ in sample])),
                            np.array([float(yy) for _, _, yy in sample]))
    return {
        "n": n,
        "price_ms": round(t_price * 1000, 2), "risk_ms": round(t_risk * 1000, 2),
        "solve_ms": round(t_solve * 1000, 1),
        "price_per_sec": round(n / t_price), "solve_per_sec": round(n / t_solve),
        "max_yield_error": float(np.nanmax(np.abs(solved - y))),
        "unsolved": int(np.isnan(solved).sum()),
        "decimal_us_per_bond": round(t_ref * 1e6, 1),
        "speedup": round((n / t_price) * t_ref),
        "parity_bonds": len(sample), "parity_max_abs_diff": float(np.max(np.abs(fast - ref))),
    }


ROUTES = {"/api/price": compute, "/api/speed": speed}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        fn = ROUTES.get(self.path)
        if fn is None:
            return self._send(404, b"not found", "text/plain")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self._send(200, json.dumps(fn(body)).encode(), "application/json")
        except (ValueError, KeyError, TypeError, ArithmeticError, RuntimeError) as exc:
            self._send(400, json.dumps({"error": f"{type(exc).__name__}: {exc}"}).encode(), "application/json")

    def log_message(self, *args) -> None:  # keep the console quiet
        pass


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    print(f"Bond calculator on http://{host}:{port}  (Ctrl-C to stop)")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
