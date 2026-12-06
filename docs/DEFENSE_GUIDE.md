# Defense guide: bond math cheat sheet + likely questions

## Bond math in ten lines
1. **Dirty price** = PV of all remaining cash flows. **Clean** = dirty - accrued (what is quoted).
2. **Accrued interest** = coupon rate x time elapsed in the current coupon period (day count decides "time").
3. **Street yield** y: discount each flow at (1 + y/f) per period, f = coupons per year.
4. **w** = fraction of the current period still to run. First flow is discounted w periods, then w+1, w+2...
5. **Par rule**: yield = coupon on a coupon date => price = 100. Premium if coupon > yield, discount if less.
6. **Macaulay duration** = PV-weighted average time of the flows (years). **Modified** = Macaulay / (1 + y/f) = -dP/dy / P.
7. **DV01** = price change for 1bp = modified duration x dirty price x 0.0001.
8. **Convexity** = (d2P/dy2) / P; it corrects the duration estimate for large yield moves.
9. **Zero curve**: PV = sum(cash flow x discount factor at pay date). **z-spread** = constant spread over the curve that reprices the bond.
10. **Price elasticity of demand** e = d ln q / d ln p. |e| > 1: raising price lowers revenue. Price-yield elasticity = modified duration x y (different concept).

## Where things live (for "change it live" questions)
| Change requested | Touch |
|---|---|
| New day count | `daycount.py`: enum + `days_between` / `year_fraction`, add alias |
| Holiday calendar | pass `Calendar(holidays=frozenset({...}))` into `Bond` |
| Different compounding (annual/continuous) | `pricing._terms` (one place: the discount factor `v`) |
| Ex-coupon period | `remaining_flows`: drop the next coupon if settle is within the ex-date window |
| Callable / amortising | new cash-flow generator feeding `RemainingFlows.amounts()` |
| Another price quote (spread, discount margin) | add a solver in `curve.py`; reuse `solver.safeguarded_newton` |
| Faster at scale | `fast.py`: cache `BondBook`, shard by process |

## Likely questions
**Why Decimal for the reference path?** Binary floats cannot represent 0.0575; Decimal with one explicit context (50 digits, half-even) makes results identical on every machine and lets tests demand 1e-30 agreement with closed forms.

**Why is the NumPy path trustworthy?** Parity contract |dP| <= 1e-9 against the Decimal path, checked by Hypothesis on random bonds (observed ~6e-14), plus a 1M-bond yield round trip.

**How do you know the engine is right, not just self-consistent?** Excel's published PRICE, YIELD, DURATION and MDURATION examples reproduce to the documented digits; the 10-year 5% @ 6% bond matches the closed-form annuity; the ISDA ACT/ACT example matches 0.497724.

**Why define w by the bond's own day count over the reference period?** It makes par-at-coupon-date exact for every convention. Spreadsheets using a fixed 360/f or 365/f period for ACT/360 and ACT/365F can differ slightly; I chose the invariant over copying a quirk.

**Does the yield solver always converge?** Price is strictly decreasing in y, so a bracket exists; Newton steps are taken only inside the bracket, otherwise bisect. Worst case is linear, typical case quadratic. The NumPy solver iterates on ln P because price-space Newton overshoots on long convex bonds (found and fixed during the build).

**What is unidentifiable?** If 30/360 counts zero days to maturity (30 Mar -> 31 Mar), price is flat in yield, so the engine rejects the yield request instead of returning a meaningless number.

**What breaks at 10x?** Schedule construction in Python (~5k bonds/s uncached) is far slower than the kernel (~20M/s). Schedules are now cached by term sheet (lru_cache, 4,096 entries): 4.7x on 20k positions over 2k bonds; after that, Decimal flow extraction (~60-95k/s) dominates. Next: vectorise dates, shard across processes.

**Is anything non-deterministic?** The Decimal path is bit-exact everywhere. The float64 path is deterministic for a fixed binary and CPU; SIMD exp/log may differ in the last bit across CPUs, which is why parity is stated as a tolerance, not equality.

**What did the AI get wrong?** See SUBMISSION.md section 8: overflow to NaN in the solver bracket, price-space Newton divergence, a wrong 30/360 test vector, the zero-day 30/360 edge case surfaced by Hypothesis, a batch crash on short CSV rows, and mis-measured benchmarks (cold latency without schedule building, a misquoted bottleneck, a warm-cache 14x claim that is really 4.7x).

**Elasticity assumption?** The brief is silent, so: constant-elasticity demand q = A p^e, estimated by log-log OLS with a t-based confidence interval; revenue impact is exact under that model; the profit-maximising markup p = c e/(1+e) applies only when e < -1.

**Limits you should volunteer:** long ICMA stubs use the day-count ratio over the notional period (not a full quasi-coupon split); street-yield compounding only; weekends-plus-injected-holidays calendar; T-bill style money-market yields are out of scope.
