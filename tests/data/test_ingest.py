"""Idempotent ingest of NSE index and F&O files into the curated store."""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from sigmacurve.data import ingest as ingest_module
from sigmacurve.data.__main__ import build_parser, main
from sigmacurve.data.ingest import (
    IngestResult,
    ingest_fo_day,
    ingest_index_day,
    ingest_range,
    rebuild_instruments,
)
from sigmacurve.data.nse_bhavcopy import unzip_single
from sigmacurve.data.nse_download import (
    BhavcopyDownload,
    BhavcopyUnavailable,
    IndexCloseUnavailable,
    bhavcopy_url,
    legacy_bhavcopy_url,
)
from sigmacurve.data.schema import INGEST_LOG_COLUMNS
from sigmacurve.data.store import DataStore

FIXTURES = Path(__file__).parent / "fixtures"
FO_FIXTURE = (FIXTURES / "fo02JAN2025bhav.csv").read_bytes()
INDEX_FIXTURE = (FIXTURES / "ind_close_all_02012025.csv").read_bytes()
NIFTY_CLOSE = 24188.65
HTML = b"<html><head><title>Error</title></head><body>Access denied</body></html>" * 5


def _zip(name: str, data: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, data)
    return buf.getvalue()


def _legacy_csv(day: date) -> bytes:
    """Fixture CSV re-dated to ``day`` so each day has distinct raw content."""
    return FO_FIXTURE.replace(b"02-JAN-2025", f"{day:%d-%b-%Y}".upper().encode())


def _stub_fo(day: date, **_: object) -> BhavcopyDownload:
    _, name = legacy_bhavcopy_url(day)
    return BhavcopyDownload(_zip(name.removesuffix(".zip"), _legacy_csv(day)), name, "stub://")


def _stub_index(day: date, **_: object) -> bytes:
    return INDEX_FIXTURE.replace(b"02-01-2025", f"{day:%d-%m-%Y}".encode())


def _count(store: DataStore, where: str = "true") -> int:
    return int(store.query(f"select count(*) n from daily_bars where {where}")["n"][0])


def _files(root: Path, sub: str) -> list[Path]:
    return [p for p in (root / sub).rglob("*") if p.is_file()]


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingest_module, "_sleep", lambda _s: None)


@pytest.fixture
def store(tmp_path: Path) -> DataStore:
    return DataStore(tmp_path)


def test_ingest_day_writes_raw_and_curated(store: DataStore) -> None:
    r = ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    assert r.status == "ingested" and r.rows > 0 and r.raw_file_id is not None
    assert r.detail == ""
    assert _count(store) == r.rows
    assert list((store.root / "raw" / "nse_bhavcopy").rglob("*.csv.zip"))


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
    assert r.detail == "HTTP 404"


def test_unavailable_index_day_is_recorded_not_raised(store: DataStore) -> None:
    def boom(d: date, **_: object) -> bytes:
        raise IndexCloseUnavailable(d, 404)

    r = ingest_index_day(store, date(2025, 1, 2), fetch=boom)
    assert r.status == "unavailable" and r.rows == 0 and r.raw_file_id is None


def test_server_error_after_retries_is_failed_not_unavailable(store: DataStore) -> None:
    def fo_503(d: date, **_: object) -> BhavcopyDownload:
        raise BhavcopyUnavailable(d, 503, "HTTP 503")

    def index_transport(d: date, **_: object) -> bytes:
        raise IndexCloseUnavailable(d, 0, "ConnectError: boom")

    fo = ingest_fo_day(store, date(2025, 1, 2), fetch=fo_503)
    assert fo.status == "failed" and fo.detail == "HTTP 503"
    idx = ingest_index_day(store, date(2025, 1, 2), fetch=index_transport)
    assert idx.status == "failed" and idx.detail == "ConnectError: boom"


def test_html_body_is_invalid_content_and_stores_nothing(store: DataStore) -> None:
    day = date(2025, 1, 2)

    def fo_html(d: date, **_: object) -> BhavcopyDownload:
        return BhavcopyDownload(HTML, bhavcopy_url(d)[1], "stub://")

    fo = ingest_fo_day(store, day, fetch=fo_html)
    idx = ingest_index_day(store, day, fetch=lambda d, **_: HTML)
    assert fo.status == "invalid_content" and "zip" in fo.detail
    assert idx.status == "invalid_content" and "Index Name" in idx.detail
    assert _files(store.root, "raw") == []
    assert _files(store.root, "curated") == []


def test_zero_nifty_rows_is_no_rows_and_writes_nothing(store: DataStore) -> None:
    day = date(2025, 1, 2)
    header, rest = FO_FIXTURE.split(b"\n", 1)
    banknifty_only = b"\n".join(
        [header, *[line for line in rest.split(b"\n") if b",BANKNIFTY," in line]]
    )
    name = legacy_bhavcopy_url(day)[1]

    def fo(d: date, **_: object) -> BhavcopyDownload:
        return BhavcopyDownload(_zip("x.csv", banknifty_only), name, "stub://")

    r = ingest_fo_day(store, day, fetch=fo)
    assert r.status == "no_rows" and r.rows == 0
    assert _files(store.root, "raw") == []
    assert _files(store.root, "curated") == []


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


def test_rerun_reads_raw_from_disk_and_makes_no_fetch_calls(store: DataStore) -> None:
    calls: list[date] = []

    def fo(d: date, **kw: object) -> BhavcopyDownload:
        calls.append(d)
        return _stub_fo(d, **kw)

    def index(d: date, **kw: object) -> bytes:
        calls.append(d)
        return _stub_index(d, **kw)

    first = ingest_range(
        store,
        date(2025, 1, 2),
        date(2025, 1, 3),
        log=lambda _s: None,
        fetch_fo=fo,
        fetch_index=index,
    )
    assert len(calls) == 4 and all(r.status == "ingested" for r in first)
    calls.clear()
    again = ingest_range(
        store,
        date(2025, 1, 2),
        date(2025, 1, 3),
        log=lambda _s: None,
        fetch_fo=fo,
        fetch_index=index,
    )
    assert calls == []
    assert [r.status for r in again] == ["already_present"] * 4
    assert [r.raw_file_id for r in again] == [r.raw_file_id for r in first]


def test_raw_on_disk_without_curated_is_parsed_without_fetching(store: DataStore) -> None:
    day = date(2025, 1, 2)
    download = _stub_fo(day)
    store.write_raw("nse_bhavcopy", day, download.filename, download.content)

    def never(d: date, **_: object) -> BhavcopyDownload:
        raise AssertionError("fetch must not be called")

    r = ingest_fo_day(store, day, fetch=never)
    assert r.status == "ingested" and r.rows == 6


def test_udiff_raw_on_disk_is_preferred_over_legacy(store: DataStore) -> None:
    day = date(2026, 7, 3)
    udiff = (FIXTURES / "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv").read_bytes()
    store.write_raw("nse_bhavcopy", day, bhavcopy_url(day)[1], _zip("u.csv", udiff))
    store.write_raw("nse_bhavcopy", day, legacy_bhavcopy_url(day)[1], _stub_fo(day).content)
    r = ingest_fo_day(store, day, fetch=lambda d, **_: pytest.fail("no fetch"))
    assert r.status == "ingested"
    sources = store.query("select distinct source from daily_bars")["source"].tolist()
    assert sources == ["nse_bhavcopy_udiff"]


def test_exception_on_one_day_is_failed_and_next_day_still_ingested(
    store: DataStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_parse = ingest_module.parse_bhavcopy

    def flaky(content: bytes, raw: object) -> pd.DataFrame:
        if b"02-JAN-2025" in unzip_single(content):
            raise RuntimeError("parser blew up")
        return real_parse(content, raw)  # type: ignore[arg-type]

    monkeypatch.setattr(ingest_module, "parse_bhavcopy", flaky)
    results = ingest_range(
        store,
        date(2025, 1, 2),
        date(2025, 1, 3),
        log=lambda _s: None,
        fetch_fo=_stub_fo,
        fetch_index=_stub_index,
    )
    assert [r.status for r in results] == ["ingested", "failed", "ingested", "ingested"]
    assert results[1].detail == "RuntimeError: parser blew up"


def test_failed_and_unavailable_days_are_written_to_ingest_log(store: DataStore) -> None:
    def fo(d: date, **kw: object) -> BhavcopyDownload:
        if d == date(2025, 1, 2):
            raise BhavcopyUnavailable(d, 503, "HTTP 503")
        return _stub_fo(d, **kw)

    def index(d: date, **kw: object) -> bytes:
        if d == date(2025, 1, 3):
            raise IndexCloseUnavailable(d, 404)
        return _stub_index(d, **kw)

    ingest_range(
        store,
        date(2025, 1, 2),
        date(2025, 1, 4),
        log=lambda _s: None,
        fetch_fo=fo,
        fetch_index=index,
    )
    log = store.query("select * from ingest_log order by ts")
    assert tuple(log.columns) == INGEST_LOG_COLUMNS
    got = [
        (pd.Timestamp(t).date(), s, src, st, d)
        for t, s, src, st, d in zip(
            log["ts"], log["symbol"], log["source"], log["status"], log["detail"], strict=True
        )
    ]
    assert got == [
        (date(2025, 1, 2), "NIFTY", "nse_bhavcopy", "failed", "HTTP 503"),
        (date(2025, 1, 3), "*", "nse_index", "unavailable", "HTTP 404"),
    ]
    assert (log["raw_file_id"] == "").all()


def test_ingest_log_rerun_with_same_outcome_does_not_duplicate(store: DataStore) -> None:
    def fo(d: date, **_: object) -> BhavcopyDownload:
        raise BhavcopyUnavailable(d, 404)

    for _ in range(2):
        ingest_range(
            store,
            date(2025, 1, 2),
            date(2025, 1, 2),
            log=lambda _s: None,
            fetch_fo=fo,
            fetch_index=_stub_index,
        )
    assert len(store.query("select * from ingest_log")) == 1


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


@pytest.mark.parametrize(
    ("statuses", "code"),
    [
        (["ingested", "already_present", "unavailable", "no_rows", "not_trading_day"], 0),
        (["ingested", "failed"], 1),
        (["ingested", "invalid_content"], 1),
    ],
)
def test_cli_ingest_exit_code_and_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    statuses: list[str],
    code: int,
) -> None:
    def fake_range(store: DataStore, start: date, end: date, **_: object) -> list[IngestResult]:
        return [IngestResult(start, s, 0, None) for s in statuses]  # type: ignore[arg-type]

    monkeypatch.setattr("sigmacurve.data.__main__.ingest_range", fake_range)
    argv = ["ingest", "--from", "2025-01-02", "--to", "2025-01-02", "--root", str(tmp_path)]
    assert main(argv) == code
    summary = capsys.readouterr().out.strip().splitlines()[-1]
    for status in ingest_module.STATUSES:
        assert f"{status}=" in summary
    assert f"{statuses[-1]}=1" in summary


def _no_store_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> pd.DataFrame:
        raise AssertionError("store read during F&O ingest")

    monkeypatch.setattr(DataStore, "query", refuse)
    monkeypatch.setattr(DataStore, "query_partition", refuse)


def _fo_closes(store: DataStore) -> pd.Series:
    rows = store.query("select underlying_close from daily_bars where instrument_type <> 'IDX'")
    return rows["underlying_close"]


def test_passed_underlying_close_fills_without_store_reads(
    store: DataStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as m:
        _no_store_reads(m)
        r = ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo, underlying_close=123.5)
    assert r.status == "ingested"
    assert (_fo_closes(store) == 123.5).all()


def test_standalone_fill_reads_only_the_month_partition(
    store: DataStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ingest_index_day(store, date(2025, 1, 2), fetch=_stub_index)
    seen: list[date] = []
    real = DataStore.query_partition

    def spy(self: DataStore, table: str, day: date, sql: str, params: object = None) -> object:
        seen.append(day)
        return real(self, table, day, sql, params)  # type: ignore[arg-type]

    with monkeypatch.context() as m:
        m.setattr(DataStore, "query", lambda *_a, **_k: pytest.fail("full view queried"))
        m.setattr(DataStore, "query_partition", spy)
        ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    assert seen == [date(2025, 1, 2)]
    assert (_fo_closes(store) == NIFTY_CLOSE).all()


def test_standalone_fill_without_index_leaves_nan(store: DataStore) -> None:
    ingest_fo_day(store, date(2025, 1, 2), fetch=_stub_fo)
    assert _fo_closes(store).isna().all()


def test_ingest_range_threads_index_close_into_fo(
    store: DataStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as m:
        _no_store_reads(m)
        results = ingest_range(
            store,
            date(2025, 1, 2),
            date(2025, 1, 3),
            log=lambda _s: None,
            fetch_fo=_stub_fo,
            fetch_index=_stub_index,
        )
    assert [r.status for r in results] == ["ingested"] * 4
    assert (_fo_closes(store) == NIFTY_CLOSE).all()


def test_index_parse_error_is_failed_with_message(store: DataStore) -> None:
    no_vix = b"\n".join(
        line for line in INDEX_FIXTURE.split(b"\n") if not line.startswith(b"India VIX")
    )
    r = ingest_index_day(store, date(2025, 1, 2), fetch=lambda d, **_: no_vix)
    assert r.status == "failed"
    assert r.detail == "ValueError: index INDIAVIX not found in file"
    assert _files(store.root, "curated") == []
