"""Missing-day quality checks against the trading calendar."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from sigmacurve.data.__main__ import build_parser
from sigmacurve.data.quality import (
    check_lot_sizes,
    coverage_summary,
    missing_trading_days,
    write_quality_report,
)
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


UDIFF_FIXTURE = Path(__file__).parent / "fixtures" / "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv"
UDIFF_DAY = date(2026, 7, 3)


def store_udiff_fixture(store: DataStore) -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv", UDIFF_FIXTURE.read_bytes())
    name = "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip"
    return store.write_raw("nse_bhavcopy", UDIFF_DAY, name, buf.getvalue()).id


def nifty_lots(*entries: tuple[date, int]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": "NIFTY",
            "effective_from": [e[0] for e in entries],
            "lot_size": [e[1] for e in entries],
        }
    )


def test_lot_sizes_match_yaml_for_udiff_fixture(tmp_store: DataStore) -> None:
    store_udiff_fixture(tmp_store)
    found = check_lot_sizes(tmp_store, UDIFF_DAY, UDIFF_DAY)
    assert found.empty
    assert tuple(found.columns) == DATA_QUALITY_COLUMNS


def test_lot_size_mismatch_is_reported(tmp_store: DataStore) -> None:
    raw_id = store_udiff_fixture(tmp_store)
    found = check_lot_sizes(
        tmp_store, UDIFF_DAY, UDIFF_DAY, lot_sizes=nifty_lots((date(2015, 1, 1), 75))
    )
    assert len(found) == 1
    row = found.iloc[0]
    assert row["check"] == "lot_size_mismatch"
    assert row["ts"] == UDIFF_DAY and row["symbol"] == "NIFTY"
    assert row["source"] == "nse_bhavcopy_udiff"
    assert row["raw_file_id"] == raw_id
    assert "65" in row["detail"] and "75" in row["detail"]


def test_lot_check_ignores_files_outside_range(tmp_store: DataStore) -> None:
    store_udiff_fixture(tmp_store)
    found = check_lot_sizes(
        tmp_store, date(2026, 7, 4), date(2026, 7, 31), lot_sizes=nifty_lots((date(2015, 1, 1), 75))
    )
    assert found.empty


def test_quality_report_includes_lot_size_check(
    tmp_store: DataStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store_udiff_fixture(tmp_store)
    monkeypatch.setattr(
        "sigmacurve.data.quality.load_lot_sizes", lambda: nifty_lots((date(2015, 1, 1), 75))
    )
    rep = write_quality_report(tmp_store, UDIFF_DAY, UDIFF_DAY)
    assert set(rep["check"]) == {"missing_day", "lot_size_mismatch"}
    stored = tmp_store.query('select distinct "check" from data_quality')
    assert set(stored["check"]) == {"missing_day", "lot_size_mismatch"}


def other_check_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [date(2026, 1, 23)],
            "symbol": ["NIFTY"],
            "source": ["nse_chain"],
            "check": ["other_check"],
            "detail": ["kept"],
            "source_ingested_at": [None],
            "ingested_at": [datetime(2026, 1, 1, tzinfo=UTC)],
            "data_version": ["test"],
            "raw_file_id": ["e" * 64],
        }
    )


def test_report_is_partitioned_by_check(tmp_store: DataStore) -> None:
    seed_fut_days(tmp_store, [date(2026, 1, 23)])
    write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    files = list((tmp_store.root / "curated" / "data_quality").rglob("*.parquet"))
    assert files
    assert all(f.parent.parent.parent.name == "missing_day" for f in files)


def test_report_keeps_other_checks(tmp_store: DataStore) -> None:
    seed_fut_days(tmp_store, [date(2026, 1, 23)])
    tmp_store.write_curated("data_quality", other_check_frame(), subdir="other_check")
    other = tmp_store.root / "curated" / "data_quality" / "other_check"
    assert list(other.rglob("*.parquet"))
    write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    assert list(other.rglob("*.parquet"))
    checks = tmp_store.query('select "check", count(*) n from data_quality group by 1')
    counts = dict(zip(checks["check"], checks["n"], strict=True))
    assert counts["other_check"] == 1 and counts["missing_day"] > 0


def test_report_replaces_legacy_unpartitioned_missing_day_files(tmp_store: DataStore) -> None:
    legacy = other_check_frame().assign(check="missing_day")
    tmp_store.write_curated("data_quality", legacy)  # old layout: data_quality/YYYY/MM
    assert (tmp_store.root / "curated" / "data_quality" / "2026").exists()
    write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 23))
    assert not (tmp_store.root / "curated" / "data_quality" / "2026").exists()
