"""Parser for the NSE all-indices daily close CSV (NIFTY 50, INDIA VIX) into daily_bars."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd

from sigmacurve.data._curate import finish_curated
from sigmacurve.data.store import RawFile

INDEX_SOURCE = "nse_index"
# NSE index name in the file -> symbol used in daily_bars; the only place the mapping lives.
# "CNX Nifty" is the name used before NSE renamed the index to "Nifty 50" in late 2015.
INDEX_NAMES = {"Nifty 50": "NIFTY", "CNX Nifty": "NIFTY", "India VIX": "INDIAVIX"}
_COLUMNS = {
    "name": "Index Name",
    "ts": "Index Date",
    "open": "Open Index Value",
    "high": "High Index Value",
    "low": "Low Index Value",
    "close": "Closing Index Value",
    "volume": "Volume",
}


_HEADER_START = b"Index Name,Index Date"


def validate_index_close(content: bytes) -> str:
    """Check downloaded index-close bytes before they are stored; return the problem or ""."""
    if not content.startswith(_HEADER_START):
        return f"does not start with {_HEADER_START.decode()}: {content[:40]!r}"
    return ""


def _numbers(series: pd.Series) -> pd.Series:
    """Parse numeric cells ('.06', '-.33'); '-' and blanks become NaN."""
    return pd.to_numeric(series, errors="coerce").astype("float64")


def parse_index_close(
    content: bytes, raw: RawFile, *, symbols: tuple[str, ...] = ("NIFTY", "INDIAVIX")
) -> pd.DataFrame:
    """Parse an ind_close_all CSV into the daily_bars schema for the requested symbols."""
    c = _COLUMNS
    try:
        src = pd.read_csv(io.BytesIO(content), skipinitialspace=True, dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as err:
        raise ValueError(f"index close file is not readable CSV: {err}") from err
    src.columns = pd.Index([str(col).strip() for col in src.columns])
    missing = [col for col in c.values() if col not in src.columns]
    if missing:
        raise ValueError(f"index close file lacks expected columns: {missing}")

    src = src.assign(_symbol=src[c["name"]].str.strip().map(INDEX_NAMES))
    src = src[src["_symbol"].isin(symbols)]
    for symbol in symbols:
        if not (src["_symbol"] == symbol).any():
            raise ValueError(f"index {symbol} not found in file")

    close = _numbers(src[c["close"]])
    # NSE wrote DD/MM/YYYY for part of 2015 and DD-MM-YYYY otherwise; both are day first.
    raw_ts = src[c["ts"]].str.strip().str.replace("/", "-", regex=False)
    ts = pd.to_datetime(raw_ts, format="%d-%m-%Y")
    for column, values in (("ts", ts), ("close", close)):
        if values.isna().any():
            bad = sorted(src.loc[values.isna(), "_symbol"])
            raise ValueError(f"index file has no {column} for {', '.join(bad)}")
    nan = pd.Series(np.nan, index=src.index, dtype="float64")
    out = pd.DataFrame(
        {
            "ts": ts.dt.date,
            "symbol": src["_symbol"],
            "instrument_type": "IDX",
            "expiry": pd.Series([None] * len(src), index=src.index, dtype="object"),
            "strike": nan,
            "open": _numbers(src[c["open"]]),
            "high": _numbers(src[c["high"]]),
            "low": _numbers(src[c["low"]]),
            "close": close,
            "settle": close,
            "volume": _numbers(src[c["volume"]]),
            "open_interest": nan,
            "change_in_oi": nan,
            "underlying_close": close,
        }
    )
    return finish_curated(out, INDEX_SOURCE, raw)
