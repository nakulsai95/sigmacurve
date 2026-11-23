"""Missing-day quality checks against the trading calendar."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from sigmacurve.data.__main__ import build_parser
from sigmacurve.data.quality import coverage_summary, missing_trading_days, write_quality_report
from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_QUALITY_COLUMNS
from sigmacurve.data.store import DataStore


@pytest.fixture
def tmp_store(tmp_path: Path) -> DataStore:
    return DataStore(tmp_path)


def seed_fut_days(store: DataStore, days: list[date], symbol: str = "NIFTY") -> None:
    """Write minimal NIFTY FUT daily bars (one row per day)."""
    frame = pd.DataFrame(
        {
            "ts": days,
            "symbol": symbol,
            "instrument_type": "FUT",
            "expiry": date(2026, 2, 24),
            "close": 100.0,
            "source": "nse_bhavcopy",
            "ingested_at": datetime(2026, 1, 1, tzinfo=UTC),
            "data_version": "test",
            "raw_file_id": [f"{i:064d}" for i in range(len(days))],
        }
    )
    assert set(frame.columns) <= set(DAILY_BARS_COLUMNS)
    store.write_curated("daily_bars", frame)


def test_missing_days_respects_calendar(tmp_store: DataStore) -> None:
    # bars present on 2026-01-23 and 2026-01-27 only; 24, 25 weekend; 26 holiday
    seed_fut_days(tmp_store, [date(2026, 1, 23), date(2026, 1, 27)])
    assert missing_trading_days(
        tmp_store, "NIFTY", "FUT", date(2026, 1, 23), date(2026, 1, 28)
    ) == [date(2026, 1, 28)]


def test_quality_report_rows(tmp_store: DataStore) -> None:
    seed_fut_days(tmp_store, [date(2026, 1, 23)])
    rep = write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    assert set(rep["check"]) == {"missing_day"}
    assert date(2026, 1, 27) in set(rep["ts"])
    assert not tmp_store.query("select * from data_quality").empty


def test_coverage_summary_counts(tmp_store: DataStore) -> None:
    seed_fut_days(tmp_store, [date(2026, 1, 23), date(2026, 1, 27)])
    assert coverage_summary(tmp_store, date(2026, 1, 23), date(2026, 1, 28)) == {
        "trading_days": 3,
        "days_with_fut": 2,
        "days_with_idx": 0,
        "missing_fut": 1,
        "missing_idx": 3,
    }


def test_rerun_does_not_duplicate(tmp_store: DataStore) -> None:
    seed_fut_days(tmp_store, [date(2026, 1, 23)])
    first = write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    assert len(tmp_store.query("select * from data_quality")) == len(first) > 0


def test_empty_range_yields_empty_report(tmp_store: DataStore) -> None:
    rep = write_quality_report(tmp_store, date(2026, 1, 28), date(2026, 1, 23))
    assert rep.empty
    assert tuple(rep.columns) == DATA_QUALITY_COLUMNS


def test_quality_cli_parses() -> None:
    args = build_parser().parse_args(["quality", "--from", "2026-01-01", "--to", "2026-01-31"])
    assert args.command == "quality" and args.start == date(2026, 1, 1)
