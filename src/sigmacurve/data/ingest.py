"""Resumable, idempotent ingest of NSE index and F&O daily files into the curated store.

Per trading day the index file is ingested first, then the F&O bhavcopy. For each file:

1. If a raw file for the day is already on disk it is read from there (no network);
   otherwise it is downloaded.
2. The bytes are validated (zip/header checks); invalid content is never stored.
3. If curated rows from those exact bytes exist, the day is ``already_present``.
4. The bytes are parsed; zero rows for the requested symbols is ``no_rows`` and nothing is
   stored. Otherwise the raw file is stored and the curated rows written.

Every outcome other than ingested / already_present / not_trading_day is also written to the
curated ``ingest_log`` table so a long backfill can be audited and resumed.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, get_args

import httpx
import pandas as pd

from sigmacurve.data.calendar import is_trading_day
from sigmacurve.data.instruments import build_instruments, load_lot_sizes
from sigmacurve.data.nse_bhavcopy import parse_bhavcopy, validate_bhavcopy
from sigmacurve.data.nse_download import (
    NSE_HEADERS,
    BhavcopyDownload,
    BhavcopyUnavailable,
    IndexCloseUnavailable,
    bhavcopy_url,
    fetch_bhavcopy,
    fetch_index_close,
    index_close_url,
    legacy_bhavcopy_url,
)
from sigmacurve.data.nse_index import parse_index_close, validate_index_close
from sigmacurve.data.schema import DATA_VERSION, INGEST_LOG_COLUMNS
from sigmacurve.data.store import DataStore

Status = Literal[
    "ingested",
    "already_present",
    "unavailable",
    "failed",
    "invalid_content",
    "no_rows",
    "not_trading_day",
]
STATUSES: tuple[Status, ...] = get_args(Status)
# Outcomes that need a human look; the CLI exits non-zero when any day ends in one of these.
ERROR_STATUSES: frozenset[Status] = frozenset({"failed", "invalid_content"})
_UNLOGGED: frozenset[Status] = frozenset({"ingested", "already_present", "not_trading_day"})

INDEX_RAW_SOURCE = "nse_index"
FO_RAW_SOURCE = "nse_bhavcopy"
_STEP_SOURCE = {"index": INDEX_RAW_SOURCE, "fo": FO_RAW_SOURCE}
_STEP_SYMBOL = {"index": "*", "fo": "NIFTY"}

_NETWORK_PAUSE_SECONDS = 0.5
_TIMEOUT_SECONDS = 30

_sleep = time.sleep


@dataclass(frozen=True)
class IngestResult:
    day: date
    status: Status
    rows: int
    raw_file_id: str | None
    detail: str = ""  # HTTP status, exception text or validation problem; "" when none


def _print(line: str) -> None:
    print(line, flush=True)


def _skipped(day: date) -> IngestResult:
    return IngestResult(day, "not_trading_day", 0, None)


def _not_obtained(day: date, err: BhavcopyUnavailable | IndexCloseUnavailable) -> IngestResult:
    """404 means NSE has no file for the day; anything else (5xx, transport) is a failure."""
    status: Status = "unavailable" if err.status == 404 else "failed"
    return IngestResult(day, status, 0, None, err.detail)


def _read_existing(store: DataStore, source: str, day: date, *filenames: str) -> tuple[str, bytes]:
    """The first of ``filenames`` already stored as a raw file for the day, or ("", b"")."""
    for filename in filenames:
        path = store.raw_path(source, day, filename)
        if path.exists():
            return filename, path.read_bytes()
    return "", b""


def _curate(
    store: DataStore,
    day: date,
    source: str,
    filename: str,
    content: bytes,
    problem: str,
    parse: Callable[..., pd.DataFrame],
) -> tuple[IngestResult, pd.DataFrame | None]:
    """Validate, dedupe, parse and store one file; returns the result and the written frame."""
    if problem:
        return IngestResult(day, "invalid_content", 0, None, problem), None
    raw = store.raw_file(source, day, filename, content)
    if store.has_curated("daily_bars", raw.id):
        if not raw.path.exists():
            store.write_raw(source, day, filename, content)
        return IngestResult(day, "already_present", 0, raw.id), None
    try:
        frame = parse(content, raw)
    except ValueError as err:
        return IngestResult(day, "failed", 0, None, f"{type(err).__name__}: {err}"), None
    if frame.empty:
        return IngestResult(
            day, "no_rows", 0, None, f"no rows for requested symbols in {filename}"
        ), None
    store.write_raw(source, day, filename, content)
    store.write_curated("daily_bars", frame)
    return IngestResult(day, "ingested", len(frame), raw.id), frame


def ingest_index_day(
    store: DataStore,
    day: date,
    *,
    fetch: Callable[..., bytes] = fetch_index_close,
    client: httpx.Client | None = None,
) -> IngestResult:
    """Ingest the NIFTY and INDIAVIX closes for one trading day."""
    return _ingest_index(store, day, fetch, client)[0]


def _ingest_index(
    store: DataStore, day: date, fetch: Callable[..., bytes], client: httpx.Client | None
) -> tuple[IngestResult, float | None]:
    """Ingest the index file; also return the NIFTY close when this call parsed it."""
    if not is_trading_day(day):
        return _skipped(day), None
    _, filename = index_close_url(day)
    _, content = _read_existing(store, INDEX_RAW_SOURCE, day, filename)
    if not content:
        try:
            content = fetch(day, client=client)
        except IndexCloseUnavailable as err:
            return _not_obtained(day, err), None
    problem = validate_index_close(content)
    result, frame = _curate(
        store, day, INDEX_RAW_SOURCE, filename, content, problem, parse_index_close
    )
    if frame is None:
        return result, None
    nifty = frame.loc[(frame["symbol"] == "NIFTY") & (frame["ts"] == day), "close"]
    return result, float(nifty.iloc[0]) if len(nifty) else None


def _stored_nifty_close(store: DataStore, day: date) -> float | None:
    """The NIFTY index close for ``day`` read from that day's month partition only."""
    closes = store.query_partition(
        "daily_bars",
        day,
        "select close from daily_bars "
        "where instrument_type = 'IDX' and symbol = 'NIFTY' and cast(ts as date) = ?",
        [day],
    )
    return float(closes["close"].iloc[0]) if len(closes) else None


def _fill_underlying_close(frame: pd.DataFrame, day: date, close: float | None) -> pd.DataFrame:
    """Fill missing ``underlying_close`` on rows dated ``day`` with the NIFTY index close."""
    if close is None:
        return frame
    out = frame.copy()
    on_day = out["ts"] == day
    filled = out["underlying_close"].astype("float64")
    out["underlying_close"] = filled.where(~(on_day & filled.isna()), close)
    return out


def ingest_fo_day(
    store: DataStore,
    day: date,
    *,
    fetch: Callable[..., BhavcopyDownload] = fetch_bhavcopy,
    client: httpx.Client | None = None,
    underlying_close: float | None = None,
) -> IngestResult:
    """Ingest the F&O bhavcopy for one trading day (stored UDiFF, then stored legacy, then GET).

    Legacy files carry no underlying price, so missing ``underlying_close`` values are filled
    with the NIFTY index close for the day: ``underlying_close`` when given (``ingest_range``
    passes the close it just parsed), otherwise read from that day's month partition.
    """
    if not is_trading_day(day):
        return _skipped(day)
    filename, content = _read_existing(
        store, FO_RAW_SOURCE, day, bhavcopy_url(day)[1], legacy_bhavcopy_url(day)[1]
    )
    if not content:
        try:
            download = fetch(day, client=client)
        except BhavcopyUnavailable as err:
            return _not_obtained(day, err)
        filename, content = download.filename, download.content

    def parse(data: bytes, raw: Any) -> pd.DataFrame:
        frame = parse_bhavcopy(data, raw)
        if frame.empty or not frame["underlying_close"].isna().any():
            return frame
        close = underlying_close
        if close is None:
            close = _stored_nifty_close(store, day)
        return _fill_underlying_close(frame, day, close)

    problem = validate_bhavcopy(content, filename)
    result, _ = _curate(store, day, FO_RAW_SOURCE, filename, content, problem, parse)
    return result


def _record(store: DataStore, step: str, result: IngestResult, log: Callable[[str], Any]) -> None:
    """Append an ingest_log row for outcomes that need a later look; never raises."""
    if result.status in _UNLOGGED:
        return
    row = pd.DataFrame(
        [
            {
                "ts": result.day,
                "symbol": _STEP_SYMBOL[step],
                "source": _STEP_SOURCE[step],
                "status": result.status,
                "detail": result.detail,
                "ingested_at": datetime.now(UTC),
                "data_version": DATA_VERSION,
                "raw_file_id": result.raw_file_id or "",
            }
        ],
        columns=list(INGEST_LOG_COLUMNS),
    )
    part_id = f"{result.day:%Y%m%d}-{step}-{result.status}"
    try:
        store.write_curated("ingest_log", row, part_id=part_id)
    except Exception as err:  # logging must not end the run
        log(f"{result.day.isoformat()} {step:<5} could not write ingest_log: {err}")


def _guarded(day: date, step: Callable[[], IngestResult]) -> IngestResult:
    """Run one day's step; any exception becomes a ``failed`` result instead of ending the run."""
    try:
        return step()
    except Exception as err:  # one bad day must not end a backfill
        return IngestResult(day, "failed", 0, None, f"{type(err).__name__}: {err}")


def ingest_range(
    store: DataStore,
    start: date,
    end: date,
    *,
    log: Callable[[str], Any] = _print,
    fetch_fo: Callable[..., BhavcopyDownload] = fetch_bhavcopy,
    fetch_index: Callable[..., bytes] = fetch_index_close,
) -> list[IngestResult]:
    """Ingest every calendar day in ``[start, end]``: index first, then F&O.

    A failure on one day is recorded and the run continues. The pause between requests is
    only taken when a step actually used the network, so a rerun over stored days is fast.
    """
    results: list[IngestResult] = []
    fetches = 0

    def counted(fetch: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(day: date, **kwargs: Any) -> Any:
            nonlocal fetches
            fetches += 1
            return fetch(day, **kwargs)

        return wrapper

    fo, index = counted(fetch_fo), counted(fetch_index)
    client: httpx.Client | None = None
    if fetch_fo is fetch_bhavcopy or fetch_index is fetch_index_close:
        client = httpx.Client(headers=NSE_HEADERS, timeout=_TIMEOUT_SECONDS, follow_redirects=True)
    try:
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            close: list[float | None] = [None]

            def index_step(day: date = day, close: list[float | None] = close) -> IngestResult:
                result, close[0] = _ingest_index(store, day, index, client)
                return result

            def fo_step(day: date = day, close: list[float | None] = close) -> IngestResult:
                return ingest_fo_day(store, day, fetch=fo, client=client, underlying_close=close[0])

            steps = (("index", index_step), ("fo", fo_step))
            for label, step in steps:
                before = fetches
                result = _guarded(day, step)
                results.append(result)
                detail = f" {result.detail}" if result.detail else ""
                log(f"{day.isoformat()} {label:<5} {result.status} rows={result.rows}{detail}")
                _record(store, label, result, log)
                if fetches != before:
                    _sleep(_NETWORK_PAUSE_SECONDS)
    finally:
        if client is not None:
            client.close()
    return results


def rebuild_instruments(store: DataStore) -> int:
    """Rebuild the contract master from all daily bars; returns the number of rows written."""
    instruments = build_instruments(store.query("select * from daily_bars"), load_lot_sizes())
    shutil.rmtree(store.root / "curated" / "instruments", ignore_errors=True)
    if instruments.empty:
        return 0
    store.write_curated("instruments", instruments, partition_by="first_seen")
    return len(instruments)
