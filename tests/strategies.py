"""Hypothesis strategies generating *adversarial* bonds (stubs, month ends, leap days...)."""
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import strategies as st

from bondengine import Bond, DayCount
from bondengine.dates import is_last_day_of_month


@st.composite
def bond_and_settle(draw, min_tenor_days=1, max_tenor_days=365 * 30):
    freq = draw(st.sampled_from([1, 2, 4, 12]))
    dc = draw(st.sampled_from(list(DayCount)))
    issue = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 12, 31)))
    tenor = draw(st.integers(min_value=min_tenor_days, max_value=max_tenor_days))
    maturity = issue + timedelta(days=tenor)
    coupon = Decimal(draw(st.integers(min_value=0, max_value=2000))) / 10000  # 0%..20%
    eom = is_last_day_of_month(maturity) and draw(st.booleans())
    bond = Bond(issue=issue, maturity=maturity, coupon=coupon, freq=freq, day_count=dc,
                eom=eom, long_first_stub=draw(st.booleans()))
    settle = issue + timedelta(days=draw(st.integers(min_value=0, max_value=tenor - 1)))
    return bond, settle


yields = st.integers(min_value=-100, max_value=4000).map(lambda i: Decimal(i) / 10000)  # -1%..40%
