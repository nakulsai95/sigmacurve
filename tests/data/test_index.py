from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from sigmacurve.data.nse_index import parse_index_close, validate_index_close
from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile

FIXTURE = Path(__file__).parent / "fixtures" / "ind_close_all_02012025.csv"


@pytest.fixture
def index_bytes() -> bytes:
    return FIXTURE.read_bytes()


@pytest.fixture
def raw() -> RawFile:
    return RawFile(
        id="b" * 64,
        path=Path("raw/nse/ind_close_all_02012025.csv"),
        source="nse_index",
        filename="ind_close_all_02012025.csv",
    )


def test_default_symbols_give_two_idx_rows(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw)
    assert sorted(df["symbol"]) == ["INDIAVIX", "NIFTY"]
    assert (df["instrument_type"] == "IDX").all()
    for col in ("expiry", "strike", "open_interest", "change_in_oi"):
        assert df[col].isna().all()


def test_nifty_values_match_fixture(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw)
    row = df[df["symbol"] == "NIFTY"].iloc[0]
    assert row["ts"] == date(2025, 1, 2)
    assert (row["open"], row["high"], row["low"], row["close"]) == (
        23783.0,
        24226.7,
        23751.55,
        24188.65,
    )
    assert row["volume"] == 283200811.0


def test_vix_missing_volume_is_nan(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw)
    row = df[df["symbol"] == "INDIAVIX"].iloc[0]
    assert row["close"] == 13.74 and np.isnan(row["volume"])


def test_settle_and_underlying_equal_close(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw)
    assert (df["settle"] == df["close"]).all()
    assert (df["underlying_close"] == df["close"]).all()


def test_symbols_filter(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw, symbols=("NIFTY",))
    assert len(df) == 1 and df["symbol"].iloc[0] == "NIFTY"


def test_columns_and_provenance(index_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_close(index_bytes, raw)
    assert tuple(df.columns) == DAILY_BARS_COLUMNS
    assert (df["source"] == "nse_index").all()
    assert (df["data_version"] == DATA_VERSION).all()
    assert (df["raw_file_id"] == raw.id).all()


def test_leading_dot_numbers_parse(raw: RawFile) -> None:
    body = (
        b"Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
        b"Closing Index Value,Points Change,Change(%),Volume\n"
        b"Nifty 50,02-01-2025,.5,.75,.25,.06,-.33,-.1,\n"
    )
    row = parse_index_close(body, raw, symbols=("NIFTY",)).iloc[0]
    assert row["close"] == 0.06 and row["open"] == 0.5 and np.isnan(row["volume"])


def test_missing_header_raises_value_error(raw: RawFile) -> None:
    with pytest.raises(ValueError):
        parse_index_close(b"Nifty 50,02-01-2025,1,2,3,4\n", raw)


def test_validate_index_accepts_fixture(index_bytes: bytes) -> None:
    assert validate_index_close(index_bytes) == ""


def test_validate_index_rejects_html() -> None:
    assert "Index Name,Index Date" in validate_index_close(b"<html>blocked</html>")


HEADER = (
    b"Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
    b"Closing Index Value,Points Change,Change(%),Volume\n"
)


def test_cnx_nifty_alias_maps_to_nifty(raw: RawFile) -> None:
    body = HEADER + b"CNX Nifty,02-01-2015,8288.7,8410.6,8288.7,8395.45,111.45,1.35,101887024\n"
    df = parse_index_close(body, raw, symbols=("NIFTY",))
    assert list(df["symbol"]) == ["NIFTY"] and df["close"].iloc[0] == 8395.45


def test_missing_requested_symbol_raises(raw: RawFile) -> None:
    body = HEADER + b"Nifty 50,02-01-2025,1,2,0.5,1.5,0,0,10\n"
    with pytest.raises(ValueError, match="index INDIAVIX not found in file"):
        parse_index_close(body, raw)


def test_nan_close_for_selected_row_raises(raw: RawFile) -> None:
    body = HEADER + b"Nifty 50,02-01-2025,1,2,0.5,-,0,0,10\n"
    with pytest.raises(ValueError, match="close"):
        parse_index_close(body, raw, symbols=("NIFTY",))


def test_blank_date_for_selected_row_raises(raw: RawFile) -> None:
    body = HEADER + b"Nifty 50,,1,2,0.5,1.5,0,0,10\n"
    with pytest.raises(ValueError, match="ts"):
        parse_index_close(body, raw, symbols=("NIFTY",))


def test_slash_dates_from_2015_archive_parse(raw: RawFile) -> None:
    # NSE's index file used DD/MM/YYYY for a stretch of March to June 2015.
    body = HEADER + b"CNX Nifty,10/06/2015,8022.4,8130.05,8022.4,8124.45,-22.15,-0.27,154431936\n"
    df = parse_index_close(body, raw, symbols=("NIFTY",))
    assert df["ts"].iloc[0] == date(2015, 6, 10)


def test_mixed_date_separators_in_one_file_parse(raw: RawFile) -> None:
    body = HEADER + (
        b"CNX Nifty,10/06/2015,1,2,0.5,1.5,0,0,10\nIndia VIX,10-06-2015,1,2,0.5,1.5,0,0,\n"
    )
    df = parse_index_close(body, raw)
    assert set(df["ts"]) == {date(2015, 6, 10)}


def test_ambiguous_date_is_read_day_first(raw: RawFile) -> None:
    body = HEADER + b"CNX Nifty,05/06/2015,1,2,0.5,1.5,0,0,10\n"
    df = parse_index_close(body, raw, symbols=("NIFTY",))
    assert df["ts"].iloc[0] == date(2015, 6, 5)
