"""NSE trading calendar.

A day is a trading day when it is either

- a weekday not listed under ``holidays`` in ``config/nse_holidays.yaml``, or
- a weekend day listed under ``special_sessions`` (full weekend sessions such as the
  Saturday Union Budget sessions).

Muhurat sessions are excluded on purpose: they are a token one-hour session on a holiday and
are not treated as trading days. The calendar decides which days must have data, so a wrong
entry shows up as either a false "missing data" report or an unnoticed gap.
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HOLIDAYS_PATH = Path(__file__).resolve().parents[3] / "config" / "nse_holidays.yaml"


def _as_date(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


@cache
def _load(path: Path) -> tuple[frozenset[date], frozenset[date]]:
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    holidays = {_as_date(d) for days in raw["holidays"].values() for d in days}
    sessions = {_as_date(d) for d in raw.get("special_sessions") or ()}
    return frozenset(holidays), frozenset(sessions)


def load_holidays(path: Path | None = None) -> frozenset[date]:
    """Return the set of NSE weekday holidays from the YAML file (cached per path)."""
    return _load((path or DEFAULT_HOLIDAYS_PATH).resolve())[0]


def load_special_sessions(path: Path | None = None) -> frozenset[date]:
    """Return the full weekend trading sessions from the YAML file (cached per path)."""
    return _load((path or DEFAULT_HOLIDAYS_PATH).resolve())[1]


def is_trading_day(day: date) -> bool:
    """True for a weekday that is not a listed NSE holiday, or a listed special session."""
    if day.weekday() >= 5:
        return day in load_special_sessions()
    return day not in load_holidays()


def trading_days(start: date, end: date) -> list[date]:
    """All trading days in ``[start, end]``, inclusive."""
    n = (end - start).days
    return [d for d in (start + timedelta(days=i) for i in range(n + 1)) if is_trading_day(d)]
