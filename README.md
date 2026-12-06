# Yubi Challenge: Problem 1, High-Precision Bond Pricing Engine

[![CI](https://github.com/YogitaAgrahari/yubi-challenge/actions/workflows/ci.yml/badge.svg)](https://github.com/YogitaAgrahari/yubi-challenge/actions/workflows/ci.yml)

Deterministic bond pricing with exact `Decimal` arithmetic (reference path) and a vectorised
NumPy path for high throughput. Handles term-sheet conventions, day counts, cash-flow
schedules, market-data (zero curve) pricing, risk measures and price elasticity of demand.

## Run (one command, under 3 minutes)

```bash
make run          # builds the Docker image, runs the demo on sample data, then the full test suite
```

`make run` is exactly these two Docker commands (use them directly where `make` is not installed,
e.g. Windows PowerShell; run from the repository root):

```bash
docker build -t yubi-bond-engine .
docker run --rm -v "${PWD}/out:/app/out" yubi-bond-engine
```

Expected: `DEMO RESULT: PASS`, then `326 passed` (about 45 s from a clean build). Results are
written to `out/` (`prices.csv`, `benchmarks.json`, `benchmarks.md`).

**Web calculator** (demo cases with verification, price-yield chart, cash flows, throughput panel),
then open http://localhost:8000:

```bash
make ui           # or: docker run --rm -p 8000:8000 yubi-bond-engine python -m bondengine serve --host 0.0.0.0 --port 8000
```

**Tests only:** `make test`, or `docker run --rm yubi-bond-engine python -m pytest`
(add `-e HYPOTHESIS_PROFILE=deep` after `--rm` for 1,500 examples per property).
Without Docker (Python 3.12): `make local`.

## CLI

```bash
export PYTHONPATH=src
python -m bondengine price --issue 2007-11-15 --maturity 2017-11-15 --coupon-pct 5.75 \
    --settlement 2008-02-15 --ytm-pct 6.5          # -> clean 94.63436162 (matches Excel PRICE)
python -m bondengine batch data/sample_bonds.csv -o out/prices.csv
python -m bondengine bench --quick
```

## Architecture

```
daycount.py      30/360 US, 30E/360, ACT/360, ACT/365F, ACT/ACT ISDA, ACT/ACT ICMA (exact Decimals)
businessdays.py  calendars (weekends + injected holidays), Following / ModFollowing / Preceding ...
schedule.py      coupon dates backward from maturity (no drift), EOM, short/long first stubs
bond.py          term sheet (validated, schedule built eagerly and cached)
pricing.py       reference pricer, safeguarded Newton yield solver, duration/convexity/DV01
curve.py         zero curve (log-linear DF), curve pricing, z-spread solver
fast.py          NumPy kernel: closed-form geometric series, vectorised active-set solver
demand.py        price elasticity of demand (log-log OLS + CI), revenue and markup helpers
xirr.py          XIRR (Indian convention) on business-day-adjusted payment dates
solver.py        safeguarded Newton-bisection shared by the yield, z-spread and XIRR solvers
dates.py         month arithmetic, end-of-month and leap-year helpers
batch.py cli.py demo.py bench.py webui.py
```

Data flow: `Bond` -> `build_schedule` -> `remaining_flows(bond, settle)` (exponent `w`, flows,
accrued) -> `price_from_yield` / `yield_from_price`. `fast.BondBook.from_bonds` reduces the same
flows to arrays for repricing very large books.

## Conventions (the part reviewers ask about)

* Street yield, compounded at the coupon frequency. Dirty `P = sum a_j * v^(w+j)`, `v = 1/(1+y/f)`.
* `w = days(settle, next coupon) / days(reference period)` using the bond's own day count.
  Settling on a coupon date gives `w = 1`, so *yield == coupon => price == 100* holds exactly.
* Accrued: `rate * yearfrac(period start, settle)`; ICMA uses the period ratio.
* Stubs: first coupon scaled by `days(stub)/days(notional regular period)`.
* One explicit `Decimal` context (50 digits, half-even) for every public call: bit-identical results.
* **XIRR (Indian corporate-bond convention)**, reported next to the street yield: annual
  compounding over actual days/365 to the business-day-adjusted payment dates, i.e. Excel `XIRR`
  on the cash-flow table (`src/bondengine/xirr.py`). For coupons paid more than once a year it is
  close to the street yield compounded annually; holidays that delay a payment lower it.
* Holiday calendars are injected, never guessed: `--calendar IN` (CLI), a `calendar` column (CSV)
  or the web form loads `data/holidays_in_sample.csv`. That file holds only fixed-date Indian
  market holidays (26 Jan, 1 May, 15 Aug, 2 Oct, 25 Dec); load the official NSE/RBI list for
  production via `Calendar.from_csv`.

## Tests

`make test` or `PYTHONPATH=src python -m pytest`. Property tests (Hypothesis, `derandomize=True`)
cover round-trips, par, monotonicity, pull-to-par, risk vs finite differences, Decimal/NumPy
parity (<=1e-9), schedules and calendars. `HYPOTHESIS_PROFILE=deep` runs 10x more examples.
`tests/test_quantlib_crosscheck.py` compares 240 seeded random bonds with QuantLib 1.44 (pinned;
skipped if not installed): exact agreement for ACT/ACT ICMA and for 30/360 away from the 31st and
month-end February; every other difference is reproduced to 1e-9 from two documented convention
choices (fixed c/f regular coupons vs c*yearfrac; coupon-period time vs yearfrac*f with E - A).

See `SUBMISSION.md` for the write-up, `docs/DEFENSE_GUIDE.md` for the bond-math cheat sheet and live-defense Q&A,
and `docs/CONVENTION_NOTES.md` for two known convention differences (ICMA long stubs, 30/360 days to
next coupon), measured, with the exact fix for each.
