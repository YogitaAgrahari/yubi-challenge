# Two known convention differences (not changed; fixes specified)

Both numbers below come from running `bondengine` itself (5% yield, semiannual).

## 1. ACT/ACT ICMA long first stub: 0.0077 per 100 on a zero coupon

Zero coupon, issue 2020-03-01, maturity 2025-01-15, settle 2020-05-10, ACT/ACT ICMA.

| Schedule | First coupon | `w` (fraction to next coupon) | Clean price |
|---|---|---|---|
| short first stub | 2020-07-15 | 66/182 = 0.362637 | 79.359028 |
| long first stub | 2021-01-15 | 250/184 = 1.358696 | 79.366752 |

The total time to maturity is 9.362637 periods for the short stub and 9.358696 for the long one.
That gap makes the long-stub price **0.0077 per 100 higher**, even though a zero coupon has the
same single cash flow under both schedules.

**Why.** For a long stub the engine measures the stub against one notional period: 250 actual days
over the 184-day notional period that ends at the first coupon. ICMA Rule 251, Excel `ODDFPRICE`
and QuantLib split a long stub into quasi-coupon periods instead. Settlement falls in the
quasi-period 2020-01-15 to 2020-07-15, which gives 66/182. One full quasi-period then follows
up to 2021-01-15, so `w` = 66/182 + 1 = 1.362637. That makes the long and short stubs agree, as
they must for a zero coupon. The cash flows are identical; only the discount exponent differs.

**Fix, given more time.** In `remaining_flows`, when the current period is a long stub:

1. Walk the notional dates backward from the first coupon by 12/f months. That gives the
   quasi-coupon dates.
2. Find the quasi-period `[q_start, q_end)` that contains settlement.
3. Set `w = days(settle, q_end) / days(q_start, q_end) + (number of quasi-dates after q_end up to
   the first coupon)`.

Tests to add:

- a zero coupon priced with a long stub equals the same bond priced with a short stub;
- `ODDFPRICE` reference values;
- remove the long-stub exclusion in `tests/test_quantlib_crosscheck.py`.

## 2. 30/360: days to next coupon are not additive

Excel `PRICE`/`YIELD` with basis 0, and QuantLib, set the days from settlement to the next coupon
to **E − A**: the period length minus the days accrued. The engine counts them directly:
`DSC = days30/360(settle, next coupon)`. In 30/360 these two counts are not always equal,
because the 31st and month-end February are clamped differently depending on which side of the
interval they fall.

Example: 6% semiannual 30/360 US bond, period 2015-07-14 to 2016-01-14, settlement 2015-12-31.

- A = days(14 Jul, 31 Dec) = 167, and E = 180, so E − A = **13**.
- The direct count days(31 Dec, 14 Jan) = **14**, because the 31st is clamped to 30 at the start
  of an interval.
- Engine clean price at 5%: 103.597231. With E − A it is 103.611826. The difference is
  **0.0146 per 100**.

The engine's par invariant still holds, because settling on a coupon date gives `w = 1` either
way. Accrued interest already matches Excel and QuantLib exactly; only `w` differs. The QuantLib
cross-check reproduces this difference to 1e-9, and agrees exactly whenever no date is the
31st or month-end February.

**Fix, given more time.** For the 30/360 day counts only (`THIRTY_360_US`, `THIRTY_E_360`), set
`w = (E − A) / E`, where E is the 30/360 length of the reference period and A is
`days(ref_start, settle)`. ACT bases are additive, so they are unchanged. With this rule,
accrued fraction plus `w` always equals 1, which is exactly Excel's `DSC = E − A`.

Tests to add:

- Excel `PRICE` on the 2015-12-31 case above;
- a property test: for every 30/360 bond, `A/E + w = 1`;
- tighten the 30/360 QuantLib assertion to cover every date.
