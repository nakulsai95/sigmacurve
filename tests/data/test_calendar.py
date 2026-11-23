"""NSE trading calendar: weekends and listed holidays are not trading days."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sigmacurve.data.calendar import (
    is_trading_day,
    load_holidays,
    load_special_sessions,
    trading_days,
)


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


def test_saturday_budget_session_is_trading_day() -> None:
    assert date(2025, 2, 1).weekday() == 5
    assert is_trading_day(date(2025, 2, 1))


def test_ordinary_saturday_is_not_trading_day() -> None:
    assert not is_trading_day(date(2025, 2, 8))


def test_listed_special_sessions_are_weekend_trading_days() -> None:
    sessions = load_special_sessions()
    assert {date(2015, 2, 28), date(2020, 2, 1), date(2024, 1, 20), date(2025, 2, 1)} <= sessions
    assert all(d.weekday() >= 5 for d in sessions)
    assert all(is_trading_day(d) for d in sessions)


def test_special_session_is_in_trading_days_range() -> None:
    days = trading_days(date(2024, 1, 19), date(2024, 1, 22))
    assert days == [date(2024, 1, 19), date(2024, 1, 20)]  # 22nd is a holiday


def test_muhurat_session_is_not_a_trading_day() -> None:
    assert not is_trading_day(date(2025, 10, 21))  # Diwali Laxmi Pujan, Muhurat only


def test_special_sessions_override_path(tmp_path: Path) -> None:
    f = tmp_path / "h.yaml"
    f.write_text(
        "holidays:\n  2030:\n    - 2030-01-02\nspecial_sessions:\n  - 2030-01-05\n",
        encoding="utf-8",
    )
    assert load_special_sessions(f) == frozenset({date(2030, 1, 5)})
    assert load_holidays(f) == frozenset({date(2030, 1, 2)})


def test_special_sessions_key_is_optional(tmp_path: Path) -> None:
    f = tmp_path / "h.yaml"
    f.write_text("holidays:\n  2030:\n    - 2030-01-02\n", encoding="utf-8")
    assert load_special_sessions(f) == frozenset()
