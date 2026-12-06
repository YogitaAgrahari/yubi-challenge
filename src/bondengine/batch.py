"""CSV batch pricing.  A bad row yields an ``error`` cell; it never aborts the batch."""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from .bond import Bond
from .businessdays import WEEKENDS, BusinessDayConvention, Calendar
from .daycount import DayCount
from .pricing import price_bond
from .xirr import xirr_from_dirty

DATA = Path(__file__).resolve().parents[2] / "data"
# Holiday calendars are injected from files, never guessed.  "IN" is a fixed-date sample of
# Indian market holidays; production should load the official NSE/RBI list the same way.
CALENDAR_FILES = {"IN": DATA / "holidays_in_sample.csv"}


def calendar_for(code: str | None) -> Calendar:
    """Calendar by code ('', WEEKENDS, IN; case-insensitive).  One shared object per calendar."""
    key = (code or "").strip().upper()
    if key in ("", "WEEKENDS"):
        return WEEKENDS
    if key not in CALENDAR_FILES:
        raise ValueError(f"unknown calendar {code!r} (known: WEEKENDS, {', '.join(CALENDAR_FILES)})")
    return _load_calendar(key)


@lru_cache(maxsize=None)
def _load_calendar(key: str) -> Calendar:
    return Calendar.from_csv(CALENDAR_FILES[key], name=key)


OUT_FIELDS = ["id", "settlement", "clean", "dirty", "accrued", "ytm_pct", "xirr_pct", "macaulay", "modified",
              "convexity", "dv01", "yield_elasticity", "error"]
_TRUE = {"1", "true", "yes", "y", "t"}
REQUIRED = ("issue", "maturity", "coupon_pct", "freq", "day_count", "quote_type", "quote")


def _flag(text: str) -> bool:
    return (text or "").strip().lower() in _TRUE


def row_to_bond(row: dict[str, str]) -> Bond:
    return Bond(
        id=row.get("id", ""),
        issue=date.fromisoformat(row["issue"]),
        maturity=date.fromisoformat(row["maturity"]),
        coupon=Decimal(row["coupon_pct"]) / 100,
        freq=int(row["freq"]),
        day_count=DayCount.parse(row["day_count"]),
        eom=_flag(row.get("eom", "")),
        long_first_stub=_flag(row.get("long_first_stub", "")),
        bdc=BusinessDayConvention.parse(row.get("bdc") or "ModifiedFollowing"),
        calendar=calendar_for(row.get("calendar")),
    )


def price_row(row: dict[str, str], default_settle: date | None = None) -> dict[str, str]:
    out = {k: "" for k in OUT_FIELDS}
    out["id"] = row.get("id", "")
    try:
        # csv.DictReader fills a short row's missing cells with None; reject it here, with a
        # reason, rather than letting a TypeError escape and abort the whole batch.
        missing = [k for k in REQUIRED if not (row.get(k) or "").strip()]
        if missing:
            raise ValueError(f"missing value for {', '.join(missing)}")
        bond = row_to_bond(row)
        settle = date.fromisoformat(row["settlement"]) if row.get("settlement") else default_settle
        if settle is None:
            raise ValueError("no settlement date (column or --settle)")
        qt = row["quote_type"].strip().lower()
        if qt not in ("ytm", "clean", "dirty"):
            raise ValueError("quote_type must be ytm, clean or dirty")
        value = Decimal(row["quote"]) / 100 if qt == "ytm" else Decimal(row["quote"])
        r = price_bond(bond, settle, qt, value)
        q = r.quantized(8)
        xr = xirr_from_dirty(bond, settle, r.dirty)
        out.update(settlement=settle.isoformat(), clean=q["clean"], dirty=q["dirty"],
                   accrued=q["accrued"], ytm_pct=str((r.ytm * 100).quantize(Decimal("1e-8"))),
                   xirr_pct="" if xr is None else str((xr * 100).quantize(Decimal("1e-8"))),
                   macaulay=q["macaulay"], modified=q["modified"], convexity=q["convexity"],
                   dv01=q["dv01"], yield_elasticity=q["yield_elasticity"])
    except (ValueError, KeyError, ArithmeticError, RuntimeError) as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def price_csv(src: Path, dst: Path | None = None, default_settle: date | None = None) -> list[dict[str, str]]:
    with open(src, newline="") as fh:
        rows = [price_row(r, default_settle) for r in csv.DictReader(fh)]
    if dst is not None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=OUT_FIELDS)
            w.writeheader()
            w.writerows(rows)
    return rows
