"""Parser for the legacy NSE F&O bhavcopy CSV (published before July 2026)."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile

SOURCE = "nse_bhavcopy_legacy"
_ZIP_MAGIC = b"PK"
_INDEX_INSTRUMENTS = ("FUTIDX", "OPTIDX")


def unzip_single(content: bytes) -> bytes:
    """Return the only member of a zip archive."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        if len(names) != 1:
            raise ValueError(f"expected exactly one member in zip, found {len(names)}")
        return zf.read(names[0])


def _dates(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.str.strip(), format="%d-%b-%Y").dt.date


def parse_legacy_csv(
    content: bytes, raw: RawFile, *, symbols: tuple[str, ...] = ("NIFTY",)
) -> pd.DataFrame:
    """Parse legacy bhavcopy bytes (raw CSV or zip) into the daily_bars schema."""
    if content.startswith(_ZIP_MAGIC):
        content = unzip_single(content)
    src = pd.read_csv(io.BytesIO(content), skipinitialspace=True, index_col=False)
    src = src.loc[:, [c for c in src.columns if not c.startswith("Unnamed")]]
    src = src[src["INSTRUMENT"].isin(_INDEX_INSTRUMENTS) & src["SYMBOL"].isin(symbols)]

    is_fut = src["INSTRUMENT"] == "FUTIDX"
    out = pd.DataFrame(
        {
            "ts": _dates(src["TIMESTAMP"]),
            "symbol": src["SYMBOL"].astype(str),
            "instrument_type": np.where(is_fut, "FUT", src["OPTION_TYP"].astype(str)),
            "expiry": _dates(src["EXPIRY_DT"]),
            "strike": src["STRIKE_PR"].astype("float64").where(~is_fut, np.nan),
            "open": src["OPEN"].astype("float64"),
            "high": src["HIGH"].astype("float64"),
            "low": src["LOW"].astype("float64"),
            "close": src["CLOSE"].astype("float64"),
            "settle": src["SETTLE_PR"].astype("float64"),
            "volume": src["CONTRACTS"].astype("int64"),
            "open_interest": src["OPEN_INT"].astype("int64"),
            "change_in_oi": src["CHG_IN_OI"].astype("int64"),
            "underlying_close": np.nan,
            "source": SOURCE,
            "ingested_at": datetime.now(UTC),
            "data_version": DATA_VERSION,
            "raw_file_id": raw.id,
        }
    )
    return out.loc[:, list(DAILY_BARS_COLUMNS)].reset_index(drop=True)
