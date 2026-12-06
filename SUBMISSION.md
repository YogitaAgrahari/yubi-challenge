# Problem 1 – High-Precision Bond Pricing Engine

**Candidate Name:** Yogita Agrahari
**Institution & Roll Identifier:** VIT Vellore | 23BCE2285
**GitHub Repository Link:** https://github.com/YogitaAgrahari/yubi-challenge
**Target Commit Hash:** cbb2fed68fc5471499d60ed3e9a7866d53f1b6da

## 1. Problem Definition
Price fixed-rate bonds deterministically from term sheets and market data: day counts, coupon schedules (stubs, month-ends, business-day rolls), clean/dirty price, accrued interest, yield, risk, curve valuation and price elasticity of demand, at high throughput, bit-for-bit reproducibly.

*Elasticity* (undefined in the brief): order demand q = A·p^ε, ε by log-log OLS with a confidence interval; price-yield elasticity (modified duration × y) is separate.

## 2. Solution Approach with use case
Term sheet (CSV, CLI or web form) → schedule built backward from maturity → yield, clean/dirty price or zero curve → clean, dirty, accrued, yield, XIRR, Macaulay/modified duration, convexity, DV01, elasticity. Invalid rows are rejected with reasons; books reprice via NumPy.

Use case: a desk repricing 1M bonds as yields tick.

**Trade-offs.** An exact Decimal reference (~100 µs) plus a float64 kernel (~20M bonds/s) bound by a parity contract. *w* uses the bond's own day count, so the par invariant (§5) holds for every convention. Spreadsheets fixing ACT/360 and ACT/365F periods at 360/f or 365/f may differ slightly.

## 3. User Interface Design
Stdlib web calculator: eleven demo cases verified live against Excel/closed forms, price–yield convexity chart, cash-flow PVs, 1M-bond throughput panel; CLI; batch CSV.

## 4. System Architecture & Technical Approach
P(y) = Σ a_j·v^(w+j), v = 1/(1+y/f), w = days(settle, next coupon)/days(reference period). Accrued = rate × yearfrac(period start, settle); ICMA uses the period ratio. Stub coupons scale by stub days over notional-period days. Macaulay D = Σ a_j·t_j·v^t/(f·P); modified = D·v; DV01 = modified·P·1bp.

- **Decimal** (50 digits, half-even, one explicit context): determinism.
- **Safeguarded Newton–bisection** yield solver: monotone price guarantees convergence.
- **Zero curve**: log-linear discount factors (positive forwards), z-spread solver.
- **XIRR** (Indian corporate convention): annual compounding over actual days/365 to holiday-adjusted payment dates; holiday calendars injected from CSV, never guessed.
- **NumPy kernel**: P = v^w(c₁ + c·A + R·v^m), A = (1−v^m)/u via log1p/expm1, with a vectorised active-set Newton on ln P.

## 5. Invariants, Concurrency & Edge Conditions
Property-tested (Hypothesis, derandomized): yield→price→yield round trip < 1e-12; y = coupon on a coupon date ⇒ price 100, accrued 0; price strictly decreasing in yield; clean + accrued = dirty; |clean − 100| < 1 one day before maturity; DV01/convexity match bump-and-reprice; Decimal vs NumPy |ΔP| ≤ 1e-9; bit-identical repeat runs; contiguous schedules; payment dates are business days; cached schedules equal uncached.

Edge cases: 29 Feb, month-end/EOM, short/long stubs, negative yields, zero coupons, 1-day maturity, 30/360 zero-day periods (yield rejected as unidentifiable), unattainable prices, holiday-shifted payments, bad CSV rows. Cross-checked against Excel PRICE/YIELD/DURATION/MDURATION and QuantLib 1.44 (240 random bonds; every difference explained). 326 tests (150 examples/property; 1,500 deep).

## 6. Empirical Benchmarks & Performance Metrics
Environment (`out/benchmarks.md`): Intel Core i7-13650HX (Docker), Python 3.12.8, NumPy 2.1.3, single thread, seed 2026, 4,000 random bonds (all conventions, stubs).

Decimal latency (p50/p95/p99, µs): price cold, schedule built 222/1,024/1,309; warm 99/295/448; yield solve 878/2,673/4,219.

NumPy kernel, 1M bonds, median (IQR) of 9/5/9 runs: price 49 ms (48–49), yield solve 1.02 s (1.00–1.04), bump risk 134 ms (132–135); ~2,560× the Decimal path. Parity max |ΔP| = 5.7e-14.

## 7. Trade-Off Analysis & Scalability Limits
- Float64 is deterministic per binary/CPU (SIMD exp/log may differ in the last bit); Decimal is exact everywhere.
- Long ICMA stubs use the day-count ratio over the notional period, not a full quasi-coupon split.
- At 10×, schedule building (~5k bonds/s) is the bottleneck; now cached by term sheet (20k positions over 2k bonds: 4.7× faster). Next: vectorise dates, shard processes, keep Decimal for audit sampling.

## 8. AI Assistance Audit Log
**Tools:** Claude (Anthropic) wrote and reviewed code and tests; pytest and Hypothesis verified them.

1. **Overflow → NaN.** The AI's vectorised solver bracketed at y = −f(1−1e-9); v^m reached 1e450 for long zero-coupons and 0×inf = NaN. A mixed-book parity test caught it. Fix: cap the bracket at e^600 with a 1e-12 floor.
2. **Solver divergence.** Price-space Newton overshot to y ≈ −0.8 on 100-period, high-coupon bonds (0.1% of the book, wrong yields, 5 s per 1M). Benchmark validation caught it. Fix: Newton on ln P, an active-set loop and a regression test.
3. **Wrong test vector.** The AI expected 181 days for 30/360 US 29 Feb→31 Aug; hand derivation gives 180 and the engine was right.
4. Hypothesis exposed 30/360 counting zero days between 30 and 31 March; yield solving now rejects it explicitly. Later, randomized runs caught an unguarded parity test.
5. **Batch crash.** A short CSV row reached `date.fromisoformat(None)`; the TypeError aborted the whole batch. Found by adversarial probing; fixed per row, regression-tested.
6. **Mis-measured benchmarks.** “Cold” latency excluded schedule building; the bottleneck was misquoted (90k/s, really ~5k/s); a warm-cache profile claimed 14× (truly 4.7×). Re-measured from an empty cache.
