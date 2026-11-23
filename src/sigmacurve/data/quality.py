"""Missing-day checks: compare curated daily bars against the NSE trading calendar."""

from __future__ import annotations

import shutil
from datetime import UTC, date, datetime

import pandas as pd

from sigmacurve.data.calendar import trading_days
from sigmacurve.data.schema import DATA_QUALITY_COLUMNS, DATA_VERSION
from sigmacurve.data.store import DataStore

# (symbol, instrument_type) pairs that must have a bar on every trading day.
CHECKED_SERIES: tuple[tuple[str, str], ...] = (
    ("NIFTY", "IDX"),
    ("NIFTY", "FUT"),
    ("INDIAVIX", "IDX"),
)
_SOURCE_BY_TYPE = {"FUT": "nse_bhavcopy", "IDX": "nse_index"}


def _days_present(
    store: DataStore, symbol: str, instrument_type: str, start: date, end: date
) -> set[date]:
    frame = store.query(
        "select distinct ts from daily_bars "
        "where symbol = ? and instrument_type = ? and ts between ? and ?",
        [symbol, instrument_type, start, end],
    )
    return {d.date() for d in pd.to_datetime(frame["ts"])}


def missing_trading_days(
    store: DataStore, symbol: str, instrument_type: str, start: date, end: date
) -> list[date]:
    """Trading days in ``[start, end]`` with no daily bar for the symbol and type."""
    present = _days_present(store, symbol, instrument_type, start, end)
    return [d for d in trading_days(start, end) if d not in present]


def write_quality_report(store: DataStore, start: date, end: date) -> pd.DataFrame:
    """Write a snapshot of missing-day findings to ``data_quality`` and return it."""
    now = datetime.now(UTC)
    rows = [
        {
            "ts": day,
            "symbol": symbol,
            "source": _SOURCE_BY_TYPE[instrument_type],
            "check": "missing_day",
            "detail": f"no {instrument_type} rows for {symbol} on {day.isoformat()}",
            "source_ingested_at": None,
            "ingested_at": now,
            "data_version": DATA_VERSION,
            "raw_file_id": "",
        }
        for symbol, instrument_type in CHECKED_SERIES
        for day in missing_trading_days(store, symbol, instrument_type, start, end)
    ]
    report = pd.DataFrame(rows, columns=list(DATA_QUALITY_COLUMNS))
    shutil.rmtree(store.root / "curated" / "data_quality", ignore_errors=True)
    if not report.empty:
        store.write_curated("data_quality", report)
    return report


def coverage_summary(store: DataStore, start: date, end: date) -> dict[str, int]:
    """Counts of trading days and of days with NIFTY futures / index bars."""
    days = trading_days(start, end)
    missing_fut = len(missing_trading_days(store, "NIFTY", "FUT", start, end))
    missing_idx = len(missing_trading_days(store, "NIFTY", "IDX", start, end))
    return {
        "trading_days": len(days),
        "days_with_fut": len(days) - missing_fut,
        "days_with_idx": len(days) - missing_idx,
        "missing_fut": missing_fut,
        "missing_idx": missing_idx,
    }
