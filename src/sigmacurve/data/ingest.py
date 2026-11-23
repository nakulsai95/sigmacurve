"""Idempotent ingest of NSE index and F&O daily files into the curated store."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Literal

import httpx
import pandas as pd

from sigmacurve.data.calendar import is_trading_day
from sigmacurve.data.instruments import build_instruments, load_lot_sizes
from sigmacurve.data.nse_bhavcopy import parse_bhavcopy
from sigmacurve.data.nse_download import (
    NSE_HEADERS,
    BhavcopyDownload,
    BhavcopyUnavailable,
    IndexCloseUnavailable,
    fetch_bhavcopy,
    fetch_index_close,
    index_close_url,
)
from sigmacurve.data.nse_index import parse_index_close
from sigmacurve.data.store import DataStore

Status = Literal["ingested", "already_present", "unavailable", "not_trading_day"]

_NETWORK_PAUSE_SECONDS = 0.5
_TIMEOUT_SECONDS = 30

_sleep = time.sleep


@dataclass(frozen=True)
class IngestResult:
    day: date
    status: Status
    rows: int
    raw_file_id: str | None


def _skipped(day: date) -> IngestResult:
    return IngestResult(day, "not_trading_day", 0, None)


def _unavailable(day: date) -> IngestResult:
    return IngestResult(day, "unavailable", 0, None)


def ingest_index_day(
    store: DataStore,
    day: date,
    *,
    fetch: Callable[..., bytes] = fetch_index_close,
    client: httpx.Client | None = None,
) -> IngestResult:
    """Ingest the NIFTY and INDIAVIX closes for one trading day."""
    if not is_trading_day(day):
        return _skipped(day)
    try:
        content = fetch(day, client=client)
    except IndexCloseUnavailable:
        return _unavailable(day)
    _, filename = index_close_url(day)
    raw = store.write_raw("nse_index", day, filename, content)
    if store.has_curated("daily_bars", raw.id):
        return IngestResult(day, "already_present", 0, raw.id)
    frame = parse_index_close(content, raw)
    store.write_curated("daily_bars", frame)
    return IngestResult(day, "ingested", len(frame), raw.id)


def _fill_underlying_close(store: DataStore, frame: pd.DataFrame) -> pd.DataFrame:
    """Fill missing ``underlying_close`` from the NIFTY index close stored for the same day."""
    closes = store.query(
        "select ts, close from daily_bars where instrument_type = 'IDX' and symbol = 'NIFTY'"
    )
    if closes.empty:
        return frame
    by_day = {
        pd.Timestamp(t).date(): float(c) for t, c in zip(closes["ts"], closes["close"], strict=True)
    }
    fill = frame["ts"].map(by_day).astype("float64")
    out = frame.copy()
    out["underlying_close"] = out["underlying_close"].astype("float64").fillna(fill)
    return out


def ingest_fo_day(
    store: DataStore,
    day: date,
    *,
    fetch: Callable[..., BhavcopyDownload] = fetch_bhavcopy,
    client: httpx.Client | None = None,
) -> IngestResult:
    """Ingest the F&O bhavcopy for one trading day."""
    if not is_trading_day(day):
        return _skipped(day)
    try:
        download = fetch(day, client=client)
    except BhavcopyUnavailable:
        return _unavailable(day)
    raw = store.write_raw("nse_bhavcopy", day, download.filename, download.content)
    if store.has_curated("daily_bars", raw.id):
        return IngestResult(day, "already_present", 0, raw.id)
    frame = _fill_underlying_close(store, parse_bhavcopy(download.content, raw))
    store.write_curated("daily_bars", frame)
    return IngestResult(day, "ingested", len(frame), raw.id)


def ingest_range(
    store: DataStore,
    start: date,
    end: date,
    *,
    log: Callable[[str], Any] = print,
    fetch_fo: Callable[..., BhavcopyDownload] = fetch_bhavcopy,
    fetch_index: Callable[..., bytes] = fetch_index_close,
) -> list[IngestResult]:
    """Ingest every calendar day in ``[start, end]``: index first, then F&O."""
    results: list[IngestResult] = []
    client: httpx.Client | None = None
    if fetch_fo is fetch_bhavcopy or fetch_index is fetch_index_close:
        client = httpx.Client(headers=NSE_HEADERS, timeout=_TIMEOUT_SECONDS, follow_redirects=True)
    try:
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            steps = (
                ("index", ingest_index_day(store, day, fetch=fetch_index, client=client)),
                ("fo", ingest_fo_day(store, day, fetch=fetch_fo, client=client)),
            )
            for label, result in steps:
                results.append(result)
                log(f"{day.isoformat()} {label:<5} {result.status} rows={result.rows}")
                if result.status != "not_trading_day":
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
