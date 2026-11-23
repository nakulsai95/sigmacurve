"""Idempotent ingest of NSE index and F&O files into the curated store."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from sigmacurve.data import ingest as ingest_module
from sigmacurve.data.__main__ import build_parser
from sigmacurve.data.ingest import (
    ingest_fo_day,
    ingest_index_day,
    ingest_range,
    rebuild_instruments,
)
from sigmacurve.data.nse_download import (
    BhavcopyDownload,
    BhavcopyUnavailable,
    IndexCloseUnavailable,
)
from sigmacurve.data.store import DataStore

FIXTURES = Path(__file__).parent / "fixtures"
FO_FIXTURE = (FIXTURES / "fo02JAN2025bhav.csv").read_bytes()
INDEX_FIXTURE = (FIXTURES / "ind_close_all_02012025.csv").read_bytes()
NIFTY_CLOSE = 24188.65


def _stub_fo(day: date, **_: object) -> BhavcopyDownload:
    """Fixture bytes re-dated to ``day`` so each day has distinct raw content."""
    text = FO_FIXTURE.replace(b"02-JAN-2025", f"{day:%d-%b-%Y}".upper().encode())
    return BhavcopyDownload(text, f"fo{day:%d%b%Y}bhav.csv".replace("Jan", "JAN"), "stub://")


def _stub_index(day: date, **_: object) -> bytes:
    return INDEX_FIXTURE.replace(b"02-01-2025", f"{day:%d-%m-%Y}".encode())


def _count(store: DataStore, where: str = "true") -> int:
    return int(store.query(f"select count(*) n from daily_bars where {where}")["n"][0])


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingest_module, "_sleep", lambda _s: None)


@pytest.fixture
def store(tmp_path: Path) -> DataStore:
    return DataStore(tmp_path)


def test_ingest_day_writes_raw_and_curated(store: DataStore) -> None:
    r = ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    assert r.status == "ingested" and r.rows > 0 and r.raw_file_id is not None
    assert _count(store) == r.rows
    assert list((store.root / "raw" / "nse_bhavcopy").rglob("*.csv"))


def test_ingest_day_twice_does_not_duplicate(store: DataStore) -> None:
    first = ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    again = ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    assert again.status == "already_present"
    assert again.raw_file_id == first.raw_file_id
    assert _count(store) == first.rows


def test_unavailable_day_is_recorded_not_raised(store: DataStore) -> None:
    def boom(d: date, **_: object) -> BhavcopyDownload:
        raise BhavcopyUnavailable(d, 404)

    r = ingest_fo_day(store, date(2025, 1, 2), fetch=boom)
    assert r.status == "unavailable" and r.rows == 0 and r.raw_file_id is None


def test_unavailable_index_day_is_recorded_not_raised(store: DataStore) -> None:
    def boom(d: date, **_: object) -> bytes:
        raise IndexCloseUnavailable(d, 404)

    r = ingest_index_day(store, date(2025, 1, 2), fetch=boom)
    assert r.status == "unavailable" and r.rows == 0 and r.raw_file_id is None


def test_non_trading_day_is_skipped(store: DataStore) -> None:
    assert ingest_fo_day(store, date(2026, 1, 26)).status == "not_trading_day"
    assert ingest_index_day(store, date(2026, 1, 26)).status == "not_trading_day"


def test_index_day_writes_two_idx_rows_and_is_idempotent(store: DataStore) -> None:
    r = ingest_index_day(store, date(2025, 1, 2), fetch=_stub_index)
    assert r.status == "ingested" and r.rows == 2
    assert _count(store, "instrument_type = 'IDX'") == 2
    again = ingest_index_day(store, date(2025, 1, 2), fetch=_stub_index)
    assert again.status == "already_present"
    assert _count(store) == 2


def test_fo_after_index_fills_underlying_close(store: DataStore) -> None:
    ingest_index_day(store, date(2025, 1, 2), fetch=_stub_index)
    ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    rows = store.query(
        "select underlying_close from daily_bars "
        "where instrument_type <> 'IDX' and symbol = 'NIFTY'"
    )
    assert len(rows) > 0
    assert (rows["underlying_close"] == NIFTY_CLOSE).all()


def test_ingest_range_index_then_fo_per_day(store: DataStore) -> None:
    lines: list[str] = []
    results = ingest_range(
        store,
        date(2025, 1, 2),
        date(2025, 1, 4),
        log=lines.append,
        fetch_fo=_stub_fo,
        fetch_index=_stub_index,
    )
    assert len(results) == 6
    assert [r.status for r in results] == ["ingested"] * 4 + ["not_trading_day"] * 2
    assert [r.day.day for r in results] == [2, 2, 3, 3, 4, 4]
    assert len(lines) == 6


def test_rebuild_instruments_writes_queryable_table(store: DataStore) -> None:
    for day in (date(2025, 1, 2), date(2025, 1, 3)):
        ingest_fo_day(store, day, fetch=_stub_fo)
    n = rebuild_instruments(store)
    assert n > 0
    assert len(store.query("select * from instruments")) == n
    assert rebuild_instruments(store) == n
    assert len(store.query("select * from instruments")) == n


def test_cli_parser_reads_dates_and_root(tmp_path: Path) -> None:
    args = build_parser().parse_args(
        ["ingest", "--from", "2025-01-02", "--to", "2025-01-10", "--root", str(tmp_path)]
    )
    assert args.start == date(2025, 1, 2) and args.end == date(2025, 1, 10)
    assert args.root == tmp_path
