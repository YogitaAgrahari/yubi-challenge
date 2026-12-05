# Problem 1 – High-Precision Bond Pricing Engine

**Candidate Name:** Yogita Agrahari
**Institution & Roll Identifier:** VIT Vellore | 23BCE2285
**GitHub Repository Link:** https://github.com/YogitaAgrahari/yubi-challenge
**Target Commit Hash:** cbb2fed68fc5471499d60ed3e9a7866d53f1b6da

## 1. Problem Definition
Price fixed-rate bonds deterministically from term sheets and market data: day counts, coupon schedules (stubs, month-ends, business-day rolls), clean/dirty price, accrued interest, yield, risk, curve valuation and price elasticity of demand, at high throughput and bit-for-bit reproducibly.

*Elasticity assumption:* the brief does not define it. Order demand is modelled as q = A·p^ε, with ε estimated by log-log OLS plus a confidence interval. Price-yield elasticity (modified duration × y) is separate.

## 2. Solution Approach with use case
Term sheet (CSV, CLI or web form) → schedule built backward from maturity → yield, clean/dirty price or zero curve → clean, dirty, accrued, yield, Macaulay/modified duration, convexity, DV01, elasticity. Invalid rows are rejected with a reason; whole books reprice through NumPy.

Use case: a desk repricing 1M bonds as yields tick.

**Trade-offs.** An exact Decimal reference (~100 µs) plus a float64 kernel (~23M bonds/s) bound by a parity contract. The discount exponent *w* uses the bond's own day count over its reference period, so "yield = coupon on a coupon date ⇒ price 100" holds for every convention. Spreadsheets fixing ACT/360 and ACT/365F periods at 360/f or 365/f may differ slightly.

## 3. User Interface
Stdlib web calculator, CLI, batch CSV.

## 4. System Architecture & Technical Approach
P(y) = Σ a_j·v^(w+j), v = 1/(1+y/f), w = days(settle, next coupon)/days(reference period). Accrued = rate × yearfrac(period start, settle); ICMA uses the period ratio. Stub coupons scale by stub days over notional-period days. Macaulay D = Σ a_j·t_j·v^t/(f·P); modified = D·v; DV01 = modified·P·1bp.

- **Decimal** (50 digits, half-even, one explicit context): determinism.
- **Safeguarded Newton–bisection** yield solver: monotone price guarantees convergence.
- **Zero curve**: log-linear discount factors (positive forwards), z-spread solver.
- **NumPy kernel**: P = v^w(c₁ + c·A + R·v^m), A = (1−v^m)/u via log1p/expm1, with a vectorised active-set Newton on ln P.

## 5. Invariants, Concurrency & Edge Conditions
Property-tested (Hypothesis, derandomized):
- yield→price→yield round trip < 1e-12
- y = coupon on a coupon date ⇒ price 100, accrued 0
- price strictly decreasing in yield; clean + accrued = dirty
- |clean − 100| < 1 one day before maturity
- DV01/convexity match bump-and-reprice
- Decimal vs NumPy |ΔP| ≤ 1e-9
- bit-identical repeat runs; contiguous schedules; payment dates are business days

Edge cases: 29 Feb, month-end/EOM, short/long stubs, negative yields, zero coupons, 1-day maturity, 30/360 zero-day periods (yield rejected as unidentifiable), unattainable prices, bad CSV rows. Cross-checked against Excel PRICE, YIELD, DURATION, MDURATION. 74 tests (150 examples/property; 1,500 in the deep profile).

## 6. Empirical Benchmarks & Performance Metrics
Environment (`out/benchmarks.md`): Intel Core i7-13650HX (Docker), Python 3.12.8, NumPy 2.1.3, single thread, seed 2026, 4,000 random bonds (all conventions, stubs).

| Path | p50 | p95 | p99 |
|---|---|---|---|
| Decimal price | 96 µs | 276 µs | 407 µs |
| Decimal yield solve | 825 µs | 2.6 ms | 4.0 ms |

NumPy kernel, 1M bonds: price 43 ms (23M/s), yield solve 0.98 s, bump risk 122 ms; ~2,760× the Decimal path. Parity max |ΔP| = 5.7e-14.

## 7. Trade-Off Analysis & Scalability Limits
- Float64 results are deterministic per binary/CPU (SIMD exp/log can differ in the last bit); Decimal is exact everywhere.
- Calendars: weekends plus injected holidays; none guessed.
- Long ICMA stubs use the day-count ratio over the notional period, not a full quasi-coupon split.
- At 10×, Python schedule building (~90k bonds/s) bottlenecks before the kernel. Remedy: cache schedules by term-sheet hash, vectorise dates, shard across processes, keep Decimal for audit sampling.

## 8. AI Assistance Audit Log
**Tools:** Claude (Anthropic) wrote and reviewed code and tests; pytest and Hypothesis verified them.

1. **Overflow → NaN.** The AI's vectorised solver bracketed at y = −f(1−1e-9); v^m reached 1e450 for long zero-coupons and 0×inf = NaN. A mixed-book parity test caught it. Fix: cap the bracket at e^600 with a 1e-12 floor.
2. **Solver divergence.** Price-space Newton overshot to y ≈ −0.8 on 100-period, high-coupon bonds (0.1% of the book, wrong yields, 5 s per 1M). Benchmark validation caught it. Fix: Newton on ln P, an active-set loop and a regression test.
3. **Wrong test vector.** The AI expected 181 days for 30/360 US 29 Feb→31 Aug; hand derivation gives 180 and the engine was right.
4. Hypothesis exposed 30/360 counting zero days between 30 and 31 March; yield solving now rejects it explicitly. Randomized runs later caught a parity test missing this guard.
5. **Batch crash.** A short CSV row reached `date.fromisoformat(None)`; the TypeError aborted the whole batch. Found by adversarial probing; fixed per row, regression-tested.
