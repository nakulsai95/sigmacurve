"""NSE trading calendar.

A day is a trading day when it is a weekday and not listed in
``config/nse_holidays.yaml``. Weekends are non-trading regardless of the file.
Special sessions (for example Muhurat trading) are not treated as trading days.
The calendar decides which days must have data, so a wrong holiday entry shows
up as either a false "missing data" report or an unnoticed gap.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache
from pathlib import Path

import yaml

DEFAULT_HOLIDAYS_PATH = Path(__file__).resolve().parents[3] / "config" / "nse_holidays.yaml"


@cache
def _load(path: Path) -> frozenset[date]:
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    out: set[date] = set()
    for days in raw["holidays"].values():
        for d in days:
            out.add(d if isinstance(d, date) else date.fromisoformat(str(d)))
    return frozenset(out)


def load_holidays(path: Path | None = None) -> frozenset[date]:
    """Return the set of NSE weekday holidays from the YAML file (cached per path)."""
    return _load((path or DEFAULT_HOLIDAYS_PATH).resolve())


def is_trading_day(day: date) -> bool:
    """True for a weekday that is not a listed NSE holiday."""
    return day.weekday() < 5 and day not in load_holidays()


def trading_days(start: date, end: date) -> list[date]:
    """All trading days in ``[start, end]``, inclusive."""
    n = (end - start).days
    return [d for d in (start + timedelta(days=i) for i in range(n + 1)) if is_trading_day(d)]
