# Yubi Challenge: Problem 1, High-Precision Bond Pricing Engine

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

Expected: `DEMO RESULT: PASS`, then `74 passed` (about 35 s from a clean build). Results are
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

## Tests

`make test` or `PYTHONPATH=src python -m pytest`. Property tests (Hypothesis, `derandomize=True`)
cover round-trips, par, monotonicity, pull-to-par, risk vs finite differences, Decimal/NumPy
parity (<=1e-9), schedules and calendars. `HYPOTHESIS_PROFILE=deep` runs 10x more examples.

See `SUBMISSION.md` for the write-up and `docs/DEFENSE_GUIDE.md` for the bond-math cheat sheet and live-defense Q&A.
