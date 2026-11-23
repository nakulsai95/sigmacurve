from __future__ import annotations

import datetime as dt
import io
import zipfile
from pathlib import Path

import pytest

from sigmacurve.data.nse_bhavcopy import parse_legacy_csv, unzip_single
from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile

FIXTURE = Path(__file__).parent / "fixtures" / "fo02JAN2025bhav.csv"


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def fixture_bytes() -> bytes:
    return FIXTURE.read_bytes()


@pytest.fixture
def raw() -> RawFile:
    return RawFile(
        id="a" * 64,
        path=Path("raw/nse/fo02JAN2025bhav.csv.zip"),
        source="nse_bhavcopy_legacy",
        filename="fo02JAN2025bhav.csv.zip",
    )


def test_parse_legacy_keeps_only_requested_symbols(fixture_bytes: bytes, raw: RawFile) -> None:
    df = parse_legacy_csv(fixture_bytes, raw)
    assert set(df["symbol"]) == {"NIFTY"}
    assert len(df) == 6


def test_parse_legacy_symbols_argument(fixture_bytes: bytes, raw: RawFile) -> None:
    df = parse_legacy_csv(fixture_bytes, raw, symbols=("BANKNIFTY",))
    assert len(df) == 1
    assert df.iloc[0]["symbol"] == "BANKNIFTY"


def test_parse_legacy_future_has_nan_strike(fixture_bytes: bytes, raw: RawFile) -> None:
    df = parse_legacy_csv(fixture_bytes, raw)
    fut = df[df["instrument_type"] == "FUT"]
    assert len(fut) == 2
    assert fut["strike"].isna().all()
    assert fut["expiry"].notna().all()


def test_parse_legacy_option_row_values(fixture_bytes: bytes, raw: RawFile) -> None:
    df = parse_legacy_csv(fixture_bytes, raw)
    rows = df[(df["instrument_type"] == "CE") & (df["strike"] == 24000.0)]
    row = rows[rows["expiry"] == dt.date(2025, 1, 30)].iloc[0]
    assert row["ts"] == dt.date(2025, 1, 2)
    assert row["expiry"] == dt.date(2025, 1, 30)
    assert row["open"] == 452.0
    assert row["high"] == 640.9
    assert row["low"] == 435.0
    assert row["close"] == 612.4
    assert row["settle"] == 612.4
    assert row["volume"] == 52310
    assert row["open_interest"] == 1286450
    assert row["change_in_oi"] == 95110
    assert row["source"] == "nse_bhavcopy_legacy"
    assert row["raw_file_id"] == raw.id
    assert row["data_version"] == DATA_VERSION


def test_parse_legacy_underlying_close_is_nan(fixture_bytes: bytes, raw: RawFile) -> None:
    assert parse_legacy_csv(fixture_bytes, raw)["underlying_close"].isna().all()


def test_parse_legacy_ingested_at_single_utc_value(fixture_bytes: bytes, raw: RawFile) -> None:
    df = parse_legacy_csv(fixture_bytes, raw)
    assert df["ingested_at"].nunique() == 1
    assert df["ingested_at"].iloc[0].tzinfo is not None


def test_parse_legacy_column_set_is_exact(fixture_bytes: bytes, raw: RawFile) -> None:
    assert tuple(parse_legacy_csv(fixture_bytes, raw).columns) == DAILY_BARS_COLUMNS


def test_parse_legacy_accepts_zip_bytes(fixture_bytes: bytes, raw: RawFile) -> None:
    zipped = _zip({"fo02JAN2025bhav.csv": fixture_bytes})
    assert len(parse_legacy_csv(zipped, raw)) == 6


def test_parse_legacy_no_matching_symbol_gives_empty_frame(
    fixture_bytes: bytes, raw: RawFile
) -> None:
    df = parse_legacy_csv(fixture_bytes, raw, symbols=("MIDCPNIFTY",))
    assert df.empty
    assert tuple(df.columns) == DAILY_BARS_COLUMNS


def test_unzip_single_returns_member() -> None:
    assert unzip_single(_zip({"a.csv": b"x,y\n1,2\n"})) == b"x,y\n1,2\n"


def test_unzip_single_rejects_multiple_members() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        unzip_single(_zip({"a.csv": b"1", "b.csv": b"2"}))


def test_unzip_single_rejects_empty_zip() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        unzip_single(_zip({}))
