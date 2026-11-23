"""NSE trading calendar: weekends and listed holidays are not trading days."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sigmacurve.data.calendar import is_trading_day, load_holidays, trading_days


def test_weekend_is_not_trading_day() -> None:
    assert not is_trading_day(date(2026, 1, 24))  # Saturday


def test_republic_day_is_not_trading_day() -> None:
    assert not is_trading_day(date(2026, 1, 26))  # Monday, NSE holiday


def test_ordinary_monday_is_trading_day() -> None:
    assert is_trading_day(date(2026, 1, 19))


def test_trading_days_excludes_weekends_and_holidays() -> None:
    days = trading_days(date(2026, 1, 23), date(2026, 1, 27))
    assert days == [date(2026, 1, 23), date(2026, 1, 27)]


def test_holiday_file_covers_2015_through_2026() -> None:
    years = {d.year for d in load_holidays()}
    assert set(range(2015, 2027)) <= years


def test_load_holidays_accepts_override_path(tmp_path: Path) -> None:
    f = tmp_path / "h.yaml"
    f.write_text("holidays:\n  2030:\n    - 2030-01-02\n", encoding="utf-8")
    assert load_holidays(f) == frozenset({date(2030, 1, 2)})
