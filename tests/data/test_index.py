from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from sigmacurve.data.nse_index import parse_index_history
from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def nifty_bytes() -> bytes:
    return (FIXTURES / "nifty50_index_2025-01.json").read_bytes()


@pytest.fixture
def vix_bytes() -> bytes:
    return (FIXTURES / "india_vix_2025-01.json").read_bytes()


@pytest.fixture
def raw() -> RawFile:
    return RawFile(
        id="b" * 64,
        path=Path("raw/niftyindices/nifty50_index_2025-01.json"),
        source="nse_index",
        filename="nifty50_index_2025-01.json",
    )


def test_index_rows_are_idx_type(nifty_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_history(nifty_bytes, raw, symbol="NIFTY")
    assert (df["instrument_type"] == "IDX").all() and len(df) == 5
    assert df["expiry"].isna().all() and df["strike"].isna().all()
    assert df["volume"].isna().all() and df["open_interest"].isna().all()
    assert df["change_in_oi"].isna().all()


def test_index_close_value(nifty_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_history(nifty_bytes, raw, symbol="NIFTY")
    row = df.loc[df["ts"] == date(2025, 1, 2)].iloc[0]
    assert row["close"] == 23644.80
    assert row["open"] == 23813.40 and row["high"] == 23935.00 and row["low"] == 23628.20


def test_index_columns_and_provenance(nifty_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_history(nifty_bytes, raw, symbol="NIFTY")
    assert tuple(df.columns) == DAILY_BARS_COLUMNS
    assert (df["source"] == "nse_index").all()
    assert (df["data_version"] == DATA_VERSION).all()
    assert (df["raw_file_id"] == raw.id).all()
    assert (df["symbol"] == "NIFTY").all()


def test_index_settle_and_underlying_equal_close(nifty_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_history(nifty_bytes, raw, symbol="NIFTY")
    assert (df["settle"] == df["close"]).all()
    assert (df["underlying_close"] == df["close"]).all()


def test_vix_fixture_parses(vix_bytes: bytes, raw: RawFile) -> None:
    df = parse_index_history(vix_bytes, raw, symbol="INDIAVIX")
    assert len(df) == 5 and (df["symbol"] == "INDIAVIX").all()
    assert df.loc[df["ts"] == date(2025, 1, 3), "close"].iloc[0] == 14.82


def test_inner_payload_may_already_be_a_list(nifty_bytes: bytes, raw: RawFile) -> None:
    inner = json.loads(json.loads(nifty_bytes)["d"])
    body = json.dumps({"d": inner}).encode()
    assert len(parse_index_history(body, raw, symbol="NIFTY")) == 5


def test_malformed_body_raises_value_error(raw: RawFile) -> None:
    with pytest.raises(ValueError):
        parse_index_history(b"not json", raw, symbol="NIFTY")
