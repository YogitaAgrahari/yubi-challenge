"""Tiny stdlib web calculator (no extra dependencies):  python -m bondengine serve"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .bond import Bond
from .businessdays import BusinessDayConvention
from .daycount import DayCount
from .pricing import price_bond

PAGE = """<!doctype html><meta charset=utf-8><title>Bond Pricing Engine</title>
<meta name=viewport content="width=device-width,initial-scale=1">
<style>body{font:15px system-ui;max-width:760px;margin:2rem auto;padding:0 1rem;color:#1b2430}
h1{font-size:1.3rem}form{display:grid;grid-template-columns:1fr 1fr;gap:.7rem}label{display:flex;flex-direction:column;
font-size:.8rem;color:#4a5668}input,select{padding:.45rem;font:inherit;border:1px solid #c5cdd8;border-radius:6px}
button{grid-column:1/-1;padding:.6rem;background:#1f4fd8;color:#fff;border:0;border-radius:6px;font:inherit;cursor:pointer}
table{border-collapse:collapse;margin-top:1rem;width:100%}td{padding:.35rem .5rem;border-bottom:1px solid #e3e8ef}
td:last-child{text-align:right;font-variant-numeric:tabular-nums}#err{color:#b3261e;margin-top:1rem}</style>
<h1>Bond Pricing Engine <small style=color:#6b778a>exact Decimal reference path</small></h1>
<form id=f>
<label>Issue date<input name=issue type=date value=2023-06-15></label>
<label>Maturity<input name=maturity type=date value=2033-06-15></label>
<label>Coupon %<input name=coupon_pct value=7.18></label>
<label>Frequency<select name=freq><option>1<option selected>2<option>4<option>12</select></label>
<label>Day count<select name=day_count><option>30/360<option>30E/360<option>ACT/360<option>ACT/365F
<option>ACT/ACT ISDA<option selected>ACT/ACT ICMA</select></label>
<label>Settlement<input name=settlement type=date value=2026-12-07></label>
<label>Quote type<select name=quote_type><option value=ytm>Yield % (ytm)<option value=clean>Clean price
<option value=dirty>Dirty price</select></label>
<label>Quote<input name=quote value=6.95></label>
<button>Price</button></form><div id=err></div><table id=out></table>
<script>f.onsubmit=async e=>{e.preventDefault();err.textContent='';out.innerHTML='';
const r=await fetch('/api/price',{method:'POST',body:JSON.stringify(Object.fromEntries(new FormData(f)))});
const j=await r.json();if(!r.ok){err.textContent=j.error;return}
out.innerHTML=Object.entries(j).map(([k,v])=>`<tr><td>${k}<td>${v}`).join('')}</script>"""


def compute(body: dict) -> dict:
    bond = Bond(issue=date.fromisoformat(body["issue"]), maturity=date.fromisoformat(body["maturity"]),
                coupon=Decimal(body["coupon_pct"]) / 100, freq=int(body["freq"]),
                day_count=DayCount.parse(body["day_count"]),
                bdc=BusinessDayConvention.MODIFIED_FOLLOWING)
    qt = body["quote_type"]
    value = Decimal(body["quote"]) / 100 if qt == "ytm" else Decimal(body["quote"])
    r = price_bond(bond, date.fromisoformat(body["settlement"]), qt, value).quantized(6)
    r["ytm_pct"] = str((Decimal(r["ytm"]) * 100).quantize(Decimal("1e-6")))
    return r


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
        if self.path != "/api/price":
            return self._send(404, b"not found", "text/plain")
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            self._send(200, json.dumps(compute(body)).encode(), "application/json")
        except (ValueError, KeyError, TypeError, ArithmeticError, RuntimeError) as exc:
            self._send(400, json.dumps({"error": f"{type(exc).__name__}: {exc}"}).encode(), "application/json")

    def log_message(self, *args) -> None:  # keep the console quiet
        pass


def serve(host: str = "127.0.0.1", port: int = 8000) -> None:
    print(f"Bond calculator on http://{host}:{port}  (Ctrl-C to stop)")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
