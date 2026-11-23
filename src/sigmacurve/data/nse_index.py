"""Parser for niftyindices.com index history (NIFTY 50, INDIA VIX) into the daily_bars schema."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from sigmacurve.data.nse_bhavcopy import _finish
from sigmacurve.data.store import RawFile

INDEX_SOURCE = "nse_index"
_DATE_FORMAT = "%d %b %Y"
_PRICE_KEYS = {"open": "OPEN", "high": "HIGH", "low": "LOW", "close": "CLOSE"}
_DATE_KEY = "HistoricalDate"


def _records(content: bytes) -> list[dict[str, Any]]:
    """Decode the {"d": "<json string>"} envelope (inner list may already be decoded)."""
    try:
        outer = json.loads(content)
        inner = outer["d"] if isinstance(outer, dict) else outer
        records = json.loads(inner) if isinstance(inner, str) else inner
    except (ValueError, KeyError) as err:
        raise ValueError(f"index history body is not the expected JSON envelope: {err}") from err
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ValueError("index history payload is not a list of row objects")
    return records


def parse_index_history(content: bytes, raw: RawFile, *, symbol: str) -> pd.DataFrame:
    """Parse a niftyindices.com history JSON body into the daily_bars schema."""
    src = pd.DataFrame(_records(content))
    missing = [k for k in (_DATE_KEY, *_PRICE_KEYS.values()) if k not in src.columns]
    if missing:
        raise ValueError(f"index history rows lack expected keys: {missing}")

    close = pd.to_numeric(src[_PRICE_KEYS["close"]]).astype("float64")
    nan = pd.Series(np.nan, index=src.index, dtype="float64")
    out = pd.DataFrame(
        {
            "ts": pd.to_datetime(src[_DATE_KEY].str.strip(), format=_DATE_FORMAT).dt.date,
            "symbol": symbol,
            "instrument_type": "IDX",
            "expiry": pd.Series([None] * len(src), index=src.index, dtype="object"),
            "strike": nan,
            "open": pd.to_numeric(src[_PRICE_KEYS["open"]]).astype("float64"),
            "high": pd.to_numeric(src[_PRICE_KEYS["high"]]).astype("float64"),
            "low": pd.to_numeric(src[_PRICE_KEYS["low"]]).astype("float64"),
            "close": close,
            "settle": close,
            "volume": nan,
            "open_interest": nan,
            "change_in_oi": nan,
            "underlying_close": close,
        }
    )
    return _finish(out, INDEX_SOURCE, raw)
