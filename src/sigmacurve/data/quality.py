"""Data-quality checks written to the curated ``data_quality`` table.

- ``missing_day``: a trading day with no daily bar for a checked series.
- ``lot_size_mismatch``: a UDiFF file's ``NewBrdLotQty`` for NIFTY differs from
  ``config/lot_sizes.yaml`` on that day.
"""

from __future__ import annotations

import hashlib
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from sigmacurve.data.calendar import trading_days
from sigmacurve.data.instruments import _lot_size_for, load_lot_sizes
from sigmacurve.data.nse_bhavcopy import UDIFF_SOURCE, is_udiff_filename, lot_size_from_udiff
from sigmacurve.data.schema import DATA_QUALITY_COLUMNS, DATA_VERSION
from sigmacurve.data.store import DataStore

# (symbol, instrument_type) pairs that must have a bar on every trading day.
CHECKED_SERIES: tuple[tuple[str, str], ...] = (
    ("NIFTY", "IDX"),
    ("NIFTY", "FUT"),
    ("INDIAVIX", "IDX"),
)
_SOURCE_BY_TYPE = {"FUT": "nse_bhavcopy", "IDX": "nse_index"}
# Checks owned by write_quality_report; it replaces only these under curated/data_quality/<check>/.
REPORT_CHECKS: tuple[str, ...] = ("missing_day", "lot_size_mismatch")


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


def _udiff_files(store: DataStore, start: date, end: date) -> list[tuple[date, Path]]:
    """Stored UDiFF bhavcopy files dated within ``[start, end]``, in date order."""
    found: list[tuple[date, Path]] = []
    for path in (store.root / "raw" / "nse_bhavcopy").glob("*/*/BhavCopy_NSE_FO_*.csv.zip"):
        if not is_udiff_filename(path.name):
            continue
        day = datetime.strptime(path.name.split("_")[6], "%Y%m%d").date()
        if start <= day <= end:
            found.append((day, path))
    return sorted(found)


def check_lot_sizes(
    store: DataStore,
    start: date,
    end: date,
    *,
    lot_sizes: pd.DataFrame | None = None,
    symbol: str = "NIFTY",
) -> pd.DataFrame:
    """Compare each UDiFF file's lot size for ``symbol`` with the lot-size history.

    One ``lot_size_mismatch`` row per file and differing lot size, listing the expiries that
    carry it. Old contracts keep their lot until expiry after a revision, so a mismatch on a
    far expiry right after a revision date is expected and worth a look, not an error.
    """
    history = load_lot_sizes() if lot_sizes is None else lot_sizes
    now = datetime.now(UTC)
    rows = []
    for day, path in _udiff_files(store, start, end):
        content = path.read_bytes()
        lots = {e: n for (s, e), n in lot_size_from_udiff(content).items() if s == symbol}
        if not lots:
            continue
        expected = int(_lot_size_for(symbol, pd.Series([day]), history).iloc[0])
        by_lot: dict[int, list[date]] = {}
        for expiry, lot in sorted(lots.items()):
            if lot != expected:
                by_lot.setdefault(lot, []).append(expiry)
        for lot, expiries in sorted(by_lot.items()):
            listed = ", ".join(e.isoformat() for e in expiries)
            rows.append(
                {
                    "ts": day,
                    "symbol": symbol,
                    "source": UDIFF_SOURCE,
                    "check": "lot_size_mismatch",
                    "detail": f"{path.name}: NewBrdLotQty {lot} for expiries {listed}; "
                    f"lot_sizes.yaml gives {expected}",
                    "source_ingested_at": None,
                    "ingested_at": now,
                    "data_version": DATA_VERSION,
                    "raw_file_id": hashlib.sha256(content).hexdigest(),
                }
            )
    return pd.DataFrame(rows, columns=list(DATA_QUALITY_COLUMNS))


def _missing_day_rows(store: DataStore, start: date, end: date) -> pd.DataFrame:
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
    return pd.DataFrame(rows, columns=list(DATA_QUALITY_COLUMNS))


def write_quality_report(store: DataStore, start: date, end: date) -> pd.DataFrame:
    """Write a snapshot of missing-day and lot-size findings to ``data_quality``; return it."""
    parts = [_missing_day_rows(store, start, end), check_lot_sizes(store, start, end)]
    found = [p for p in parts if not p.empty]
    report = pd.concat(found, ignore_index=True) if found else parts[0]
    table = store.root / "curated" / "data_quality"
    # Files written before the table was partitioned by check sit directly under
    # data_quality/YYYY/ and hold only missing_day rows; this report supersedes them.
    for legacy in table.glob("[0-9][0-9][0-9][0-9]"):
        shutil.rmtree(legacy)
    for check in REPORT_CHECKS:
        shutil.rmtree(table / check, ignore_errors=True)
        rows = report[report["check"] == check]
        if not rows.empty:
            store.write_curated("data_quality", rows, subdir=check)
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
