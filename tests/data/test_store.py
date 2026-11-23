"""DataStore: content-addressed raw files and provenance-carrying curated Parquet."""

from __future__ import annotations

import hashlib
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from sigmacurve.data.schema import (
    DAILY_BARS_COLUMNS,
    DATA_QUALITY_COLUMNS,
    DATA_VERSION,
    INGEST_LOG_COLUMNS,
    INSTRUMENTS_COLUMNS,
    REQUIRED_COLUMNS,
)
from sigmacurve.data.settings import Settings
from sigmacurve.data.store import DataStore, RawFileConflict


def minimal_daily_bars_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [date(2025, 1, 2)],
            "symbol": ["NIFTY"],
            "instrument_type": ["FUT"],
            "close": [23800.0],
            "source": ["nse_bhavcopy"],
            "ingested_at": [datetime(2025, 1, 3, tzinfo=UTC)],
            "data_version": [DATA_VERSION],
            "raw_file_id": ["a" * 64],
        }
    )


def test_write_raw_same_bytes_is_idempotent(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    a = store.write_raw("nse_bhavcopy", date(2025, 1, 2), "fo02JAN2025bhav.csv.zip", b"abc")
    b = store.write_raw("nse_bhavcopy", date(2025, 1, 2), "fo02JAN2025bhav.csv.zip", b"abc")
    assert a == b
    assert a.id == hashlib.sha256(b"abc").hexdigest()
    assert a.path == tmp_path / "raw" / "nse_bhavcopy" / "2025" / "01" / "fo02JAN2025bhav.csv.zip"
    assert store.read_raw(a) == b"abc"


def test_write_raw_different_bytes_raises(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    store.write_raw("nse_bhavcopy", date(2025, 1, 2), "f.zip", b"abc")
    with pytest.raises(RawFileConflict):
        store.write_raw("nse_bhavcopy", date(2025, 1, 2), "f.zip", b"abd")


def test_write_curated_requires_provenance_columns(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    with pytest.raises(ValueError, match="raw_file_id"):
        store.write_curated("daily_bars", pd.DataFrame({"ts": [date(2025, 1, 2)]}))


def test_write_curated_partitions_by_year_and_month(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    path = store.write_curated("daily_bars", minimal_daily_bars_frame())
    assert path == tmp_path / "curated" / "daily_bars" / "2025" / "01" / f"part-{'a' * 12}.parquet"
    assert path.exists()


def test_query_reads_back_curated_rows(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    store.write_curated("daily_bars", minimal_daily_bars_frame())
    out = store.query("select count(*) as n from daily_bars")
    assert int(out["n"][0]) == 1


def test_query_on_empty_table_returns_no_rows(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    assert store.query("select * from daily_bars").empty
    assert "raw_file_id" in store.query("select * from daily_bars").columns


def test_settings_default_and_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("SIGMACURVE_DATA_ROOT", raising=False)
    if sys.platform == "win32":
        assert Settings().data_root == Path("D:/sigmacurve-data")
    else:
        # The D:/ default is relative off Windows, so the validator must reject it.
        with pytest.raises(ValueError, match="absolute"):
            Settings()
    monkeypatch.setenv("SIGMACURVE_DATA_ROOT", str(tmp_path / "root"))
    assert Settings().data_root == tmp_path / "root"


def test_has_curated_false_before_write_true_after(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    assert not store.has_curated("daily_bars", "a" * 64)
    store.write_curated("daily_bars", minimal_daily_bars_frame())
    assert store.has_curated("daily_bars", "a" * 64)
    assert not store.has_curated("daily_bars", "b" * 64)


def test_write_curated_leaves_no_tmp_file(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    path = store.write_curated("daily_bars", minimal_daily_bars_frame())
    assert path.exists()
    assert not list((tmp_path / "curated").rglob("*.tmp"))


def test_leftover_tmp_file_is_ignored(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    store.write_curated("daily_bars", minimal_daily_bars_frame())
    month = tmp_path / "curated" / "daily_bars" / "2025" / "01"
    other = minimal_daily_bars_frame().assign(raw_file_id="c" * 64)
    other.to_parquet(month / f"part-{'c' * 12}.parquet.tmp", index=False)
    assert not store.has_curated("daily_bars", "c" * 64)
    assert int(store.query("select count(*) n from daily_bars")["n"][0]) == 1


def test_raw_file_describes_without_writing(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    raw = store.raw_file("nse_index", date(2025, 1, 2), "x.csv", b"abc")
    assert raw.id == hashlib.sha256(b"abc").hexdigest()
    assert raw.path == store.raw_path("nse_index", date(2025, 1, 2), "x.csv")
    assert not raw.path.exists()


def test_write_curated_part_id_names_the_file(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    frame = minimal_daily_bars_frame().assign(raw_file_id="")
    path = store.write_curated("ingest_log", frame, part_id="20250102-fo-failed")
    assert path.name == "part-20250102-fo-failed.parquet"


def test_query_partition_reads_only_that_month(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    store.write_curated("daily_bars", minimal_daily_bars_frame())
    feb = minimal_daily_bars_frame().assign(ts=[date(2025, 2, 3)], raw_file_id="d" * 64)
    store.write_curated("daily_bars", feb)
    out = store.query_partition("daily_bars", date(2025, 1, 15), "select ts from daily_bars")
    assert list(pd.to_datetime(out["ts"]).dt.date) == [date(2025, 1, 2)]
    empty = store.query_partition("daily_bars", date(2025, 3, 1), "select * from daily_bars")
    assert empty.empty


def test_write_curated_subdir_nests_below_table(tmp_path: Path) -> None:
    store = DataStore(tmp_path)
    path = store.write_curated("daily_bars", minimal_daily_bars_frame(), subdir="extra")
    assert path == tmp_path / "curated" / "daily_bars" / "extra" / "2025" / "01" / (
        f"part-{'a' * 12}.parquet"
    )
    assert store.has_curated("daily_bars", "a" * 64)
    assert len(store.query("select * from daily_bars")) == 1


def test_write_curated_rejects_nested_subdir(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="subdir"):
        DataStore(tmp_path).write_curated("daily_bars", minimal_daily_bars_frame(), subdir="a/b")


def test_write_curated_rejects_null_partition_key(tmp_path: Path) -> None:
    frame = pd.concat(
        [minimal_daily_bars_frame(), minimal_daily_bars_frame().assign(ts=[None])],
        ignore_index=True,
    )
    with pytest.raises(ValueError, match="null"):
        DataStore(tmp_path).write_curated("daily_bars", frame)
    assert not (tmp_path / "curated").exists()


def test_write_curated_rejects_unknown_table(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown curated table"):
        DataStore(tmp_path).write_curated("daily_barz", minimal_daily_bars_frame())


@pytest.mark.parametrize(
    ("table", "columns"),
    [
        ("daily_bars", DAILY_BARS_COLUMNS),
        ("instruments", INSTRUMENTS_COLUMNS),
        ("data_quality", DATA_QUALITY_COLUMNS),
        ("ingest_log", INGEST_LOG_COLUMNS),
        ("option_chain", ("ts", *REQUIRED_COLUMNS)),
    ],
)
def test_empty_table_view_has_full_columns(
    tmp_path: Path, table: str, columns: tuple[str, ...]
) -> None:
    out = DataStore(tmp_path).query(f"select * from {table}")
    assert out.empty and tuple(out.columns) == columns


def test_root_with_single_quote_is_queryable(tmp_path: Path) -> None:
    store = DataStore(tmp_path / "o'brien")
    store.write_curated("daily_bars", minimal_daily_bars_frame())
    assert int(store.query("select count(*) n from daily_bars")["n"][0]) == 1
    month = store.query_partition("daily_bars", date(2025, 1, 2), "select * from daily_bars")
    assert len(month) == 1


def test_settings_rejects_relative_data_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGMACURVE_DATA_ROOT", "relative/data")
    with pytest.raises(ValueError, match="absolute"):
        Settings()
