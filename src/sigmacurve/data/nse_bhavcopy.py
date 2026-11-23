"""Parsers for NSE F&O bhavcopy: legacy CSV and UDiFF.

Legacy ``foDDMONYYYYbhav.csv`` files cover 2015 to 5 July 2024; UDiFF
``BhavCopy_NSE_FO_...`` files exist from about January 2024, so the two overlap in 2024.
The parser is chosen from the stored filename, never from the date (decision 0004).
"""

from __future__ import annotations

import io
import zipfile
from datetime import date

import numpy as np
import pandas as pd

from sigmacurve.data._curate import finish_curated
from sigmacurve.data.store import RawFile

LEGACY_SOURCE = "nse_bhavcopy_legacy"
UDIFF_SOURCE = "nse_bhavcopy_udiff"
_ZIP_MAGIC = b"PK"
_UDIFF_PREFIX = "BhavCopy_NSE_FO"
_LEGACY_HEADER = b"INSTRUMENT,SYMBOL,EXPIRY_DT"
_UDIFF_HEADER = b"TradDt,BizDt,Sgmt"
_INDEX_INSTRUMENTS = ("FUTIDX", "OPTIDX")
_UDIFF_INDEX_INSTRUMENTS = ("IDF", "IDO")
_LEGACY_COLUMNS = [
    "INSTRUMENT",
    "SYMBOL",
    "EXPIRY_DT",
    "STRIKE_PR",
    "OPTION_TYP",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "SETTLE_PR",
    "CONTRACTS",
    "OPEN_INT",
    "CHG_IN_OI",
    "TIMESTAMP",
]

# UDiFF column name -> role used by parse_udiff; the only place the layout is encoded.
_UDIFF_COLUMNS = {
    "ts": "TradDt",
    "instrument": "FinInstrmTp",
    "symbol": "TckrSymb",
    "expiry": "XpryDt",
    "strike": "StrkPric",
    "option_type": "OptnTp",
    "open": "OpnPric",
    "high": "HghPric",
    "low": "LwPric",
    "close": "ClsPric",
    "settle": "SttlmPric",
    "volume": "TtlTradgVol",
    "open_interest": "OpnIntrst",
    "change_in_oi": "ChngInOpnIntrst",
    "underlying_close": "UndrlygPric",
}


def unzip_single(content: bytes) -> bytes:
    """Return the only member of a zip archive."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        if len(names) != 1:
            raise ValueError(f"expected exactly one member in zip, found {len(names)}")
        return zf.read(names[0])


def is_udiff_filename(filename: str) -> bool:
    """True for a UDiFF bhavcopy filename; the parser is chosen from the stored filename."""
    return filename.startswith(_UDIFF_PREFIX)


def validate_bhavcopy(content: bytes, filename: str) -> str:
    """Check downloaded bhavcopy bytes before they are stored; return the problem or "".

    The content must be a zip with exactly one member whose header line carries the columns
    of the format implied by ``filename``. This catches HTML error pages served with 200.
    """
    if not content.startswith(_ZIP_MAGIC):
        return f"not a zip archive (starts with {content[:16]!r})"
    try:
        member = unzip_single(content)
    except zipfile.BadZipFile as err:
        return f"corrupt zip archive: {err}"
    except ValueError as err:
        return str(err)
    header = member.split(b"\n", 1)[0]
    expected = _UDIFF_HEADER if is_udiff_filename(filename) else _LEGACY_HEADER
    if expected not in header:
        return f"header lacks {expected.decode()}: {header[:80]!r}"
    return ""


def _read_csv(content: bytes) -> pd.DataFrame:
    """Read bhavcopy bytes (raw CSV or zip), dropping trailing-comma phantom columns."""
    if content.startswith(_ZIP_MAGIC):
        content = unzip_single(content)
    src = pd.read_csv(io.BytesIO(content), skipinitialspace=True, index_col=False)
    return src.loc[:, [c for c in src.columns if not c.startswith("Unnamed")]]


def _require(src: pd.DataFrame, columns: list[str], what: str) -> None:
    missing = sorted(col for col in columns if col not in src.columns)
    if missing:
        raise ValueError(f"{what} lacks columns: {', '.join(missing)}")


def _text(series: pd.Series) -> pd.Series:
    """String cells with surrounding whitespace removed."""
    return series.astype(str).str.strip()


def _dates(series: pd.Series, fmt: str = "%d-%b-%Y") -> pd.Series:
    return pd.to_datetime(series.str.strip(), format=fmt).dt.date


def parse_legacy_csv(
    content: bytes, raw: RawFile, *, symbols: tuple[str, ...] = ("NIFTY",)
) -> pd.DataFrame:
    """Parse legacy bhavcopy bytes (raw CSV or zip) into the daily_bars schema."""
    src = _read_csv(content)
    _require(src, _LEGACY_COLUMNS, "legacy bhavcopy")
    instrument, symbol = _text(src["INSTRUMENT"]), _text(src["SYMBOL"])
    keep = instrument.isin(_INDEX_INSTRUMENTS) & symbol.isin(symbols)
    src, instrument, symbol = src[keep], instrument[keep], symbol[keep]

    is_fut = instrument == "FUTIDX"
    out = pd.DataFrame(
        {
            "ts": _dates(src["TIMESTAMP"]),
            "symbol": symbol,
            "instrument_type": np.where(is_fut, "FUT", _text(src["OPTION_TYP"])),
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
        }
    )
    return finish_curated(out, LEGACY_SOURCE, raw)


def parse_udiff(
    content: bytes, raw: RawFile, *, symbols: tuple[str, ...] = ("NIFTY",)
) -> pd.DataFrame:
    """Parse UDiFF bhavcopy bytes (raw CSV or zip) into the daily_bars schema."""
    c = _UDIFF_COLUMNS
    src = _read_csv(content)
    _require(src, list(c.values()), "UDiFF bhavcopy")
    instrument, symbol = _text(src[c["instrument"]]), _text(src[c["symbol"]])
    keep = instrument.isin(_UDIFF_INDEX_INSTRUMENTS) & symbol.isin(symbols)
    src, instrument, symbol = src[keep], instrument[keep], symbol[keep]

    is_fut = instrument == "IDF"
    out = pd.DataFrame(
        {
            "ts": _dates(src[c["ts"]], "%Y-%m-%d"),
            "symbol": symbol,
            "instrument_type": np.where(is_fut, "FUT", _text(src[c["option_type"]])),
            "expiry": _dates(src[c["expiry"]], "%Y-%m-%d"),
            "strike": src[c["strike"]].astype("float64").where(~is_fut, np.nan),
            "open": src[c["open"]].astype("float64"),
            "high": src[c["high"]].astype("float64"),
            "low": src[c["low"]].astype("float64"),
            "close": src[c["close"]].astype("float64"),
            "settle": src[c["settle"]].astype("float64"),
            "volume": src[c["volume"]].astype("int64"),
            "open_interest": src[c["open_interest"]].astype("int64"),
            "change_in_oi": src[c["change_in_oi"]].astype("int64"),
            "underlying_close": src[c["underlying_close"]].astype("float64"),
        }
    )
    return finish_curated(out, UDIFF_SOURCE, raw)


def lot_size_from_udiff(content: bytes) -> dict[tuple[str, date], int]:
    """Lot size per (symbol, expiry) from a UDiFF file's ``NewBrdLotQty`` (raw CSV or zip)."""
    src = _read_csv(content)
    needed = ["TckrSymb", "XpryDt", "NewBrdLotQty"]
    _require(src, needed, "UDiFF bhavcopy")
    src = src.dropna(subset=needed)
    symbols = _text(src["TckrSymb"])
    expiries = _dates(src["XpryDt"].astype(str), "%Y-%m-%d")
    lots = src["NewBrdLotQty"].astype("int64")
    return {(s, e): int(n) for s, e, n in zip(symbols, expiries, lots, strict=True)}


def parse_bhavcopy(content: bytes, raw: RawFile) -> pd.DataFrame:
    """Parse a bhavcopy file, choosing the parser from the stored filename."""
    if is_udiff_filename(raw.filename):
        return parse_udiff(content, raw)
    return parse_legacy_csv(content, raw)
