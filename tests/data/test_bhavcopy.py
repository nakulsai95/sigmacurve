from __future__ import annotations

import dataclasses
import datetime as dt
import io
import zipfile
from pathlib import Path

import pytest

from sigmacurve.data.nse_bhavcopy import (
    lot_size_from_udiff,
    parse_bhavcopy,
    parse_legacy_csv,
    parse_udiff,
    unzip_single,
    validate_bhavcopy,
)
from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile

FIXTURE = Path(__file__).parent / "fixtures" / "fo02JAN2025bhav.csv"
UDIFF_FIXTURE = Path(__file__).parent / "fixtures" / "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv"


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
def udiff_bytes() -> bytes:
    return UDIFF_FIXTURE.read_bytes()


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


def test_parse_udiff_keeps_only_requested_symbols(udiff_bytes: bytes, raw: RawFile) -> None:
    df = parse_udiff(udiff_bytes, raw)
    assert set(df["symbol"]) == {"NIFTY"}
    assert len(df) == 6


def test_parse_udiff_symbols_argument(udiff_bytes: bytes, raw: RawFile) -> None:
    df = parse_udiff(udiff_bytes, raw, symbols=("BANKNIFTY",))
    assert len(df) == 2
    assert set(df["symbol"]) == {"BANKNIFTY"}
    assert set(df["instrument_type"]) == {"FUT", "CE"}


def test_parse_udiff_future_has_nan_strike(udiff_bytes: bytes, raw: RawFile) -> None:
    df = parse_udiff(udiff_bytes, raw)
    fut = df[df["instrument_type"] == "FUT"]
    assert len(fut) == 2
    assert fut["strike"].isna().all()
    assert fut["expiry"].notna().all()


def test_parse_udiff_option_row_values(udiff_bytes: bytes, raw: RawFile) -> None:
    df = parse_udiff(udiff_bytes, raw)
    rows = df[(df["instrument_type"] == "CE") & (df["strike"] == 24000.0)]
    row = rows[rows["expiry"] == dt.date(2026, 7, 7)].iloc[0]
    assert row["ts"] == dt.date(2026, 7, 3)
    assert row["open"] == 332.9
    assert row["high"] == 391.75
    assert row["low"] == 280.8
    assert row["close"] == 300.0
    assert row["settle"] == 300.0
    assert row["volume"] == 254199
    assert row["open_interest"] == 4515810
    assert row["change_in_oi"] == -1030575
    assert row["underlying_close"] == 24270.85
    assert row["source"] == "nse_bhavcopy_udiff"
    assert row["raw_file_id"] == raw.id
    assert row["data_version"] == DATA_VERSION


def test_parse_udiff_column_set_is_exact(udiff_bytes: bytes, raw: RawFile) -> None:
    assert tuple(parse_udiff(udiff_bytes, raw).columns) == DAILY_BARS_COLUMNS


def test_parse_udiff_accepts_zip_bytes(udiff_bytes: bytes, raw: RawFile) -> None:
    zipped = _zip({"BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv": udiff_bytes})
    assert len(parse_udiff(zipped, raw)) == 6


def test_parse_udiff_no_matching_symbol_gives_empty_frame(udiff_bytes: bytes, raw: RawFile) -> None:
    df = parse_udiff(udiff_bytes, raw, symbols=("MIDCPNIFTY",))
    assert df.empty
    assert tuple(df.columns) == DAILY_BARS_COLUMNS


def test_dispatch_by_filename(fixture_bytes: bytes, udiff_bytes: bytes, raw: RawFile) -> None:
    legacy_raw = dataclasses.replace(raw, filename="fo02JAN2025bhav.csv.zip")
    udiff_raw = dataclasses.replace(raw, filename="BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip")
    assert parse_bhavcopy(fixture_bytes, legacy_raw)["source"].iloc[0] == "nse_bhavcopy_legacy"
    assert parse_bhavcopy(udiff_bytes, udiff_raw)["source"].iloc[0] == "nse_bhavcopy_udiff"


LEGACY_NAME = "fo02JAN2025bhav.csv.zip"
UDIFF_NAME = "BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip"


def test_validate_accepts_zipped_legacy_and_udiff(fixture_bytes: bytes, udiff_bytes: bytes) -> None:
    assert validate_bhavcopy(_zip({"fo02JAN2025bhav.csv": fixture_bytes}), LEGACY_NAME) == ""
    assert validate_bhavcopy(_zip({"x.csv": udiff_bytes}), UDIFF_NAME) == ""


def test_validate_rejects_html_body() -> None:
    problem = validate_bhavcopy(b"<html><body>Resource not found</body></html>" * 10, UDIFF_NAME)
    assert "zip" in problem


def test_validate_rejects_corrupt_zip() -> None:
    assert "zip" in validate_bhavcopy(b"PK\x03\x04 not really a zip", LEGACY_NAME)


def test_validate_rejects_multi_member_zip(fixture_bytes: bytes) -> None:
    content = _zip({"a.csv": fixture_bytes, "b.csv": fixture_bytes})
    assert "exactly one" in validate_bhavcopy(content, LEGACY_NAME)


def test_validate_rejects_wrong_header_for_format(fixture_bytes: bytes, udiff_bytes: bytes) -> None:
    assert "TradDt,BizDt,Sgmt" in validate_bhavcopy(_zip({"x.csv": fixture_bytes}), UDIFF_NAME)
    assert "INSTRUMENT,SYMBOL,EXPIRY_DT" in validate_bhavcopy(
        _zip({"x.csv": udiff_bytes}), LEGACY_NAME
    )


def test_lot_size_from_udiff_maps_symbol_and_expiry(udiff_bytes: bytes) -> None:
    lots = lot_size_from_udiff(_zip({"x.csv": udiff_bytes}))
    assert lots[("NIFTY", dt.date(2026, 7, 28))] == 65
    assert lots[("NIFTY", dt.date(2026, 12, 29))] == 65
    assert lots[("BANKNIFTY", dt.date(2026, 9, 29))] == 30
    assert lots[("ABCAPITAL", dt.date(2026, 8, 25))] == 3100


def test_lot_size_from_udiff_requires_lot_column() -> None:
    with pytest.raises(ValueError, match="NewBrdLotQty"):
        lot_size_from_udiff(b"TradDt,TckrSymb,XpryDt\n2026-07-03,NIFTY,2026-07-28\n")


def test_parse_legacy_strips_padded_cells(fixture_bytes: bytes, raw: RawFile) -> None:
    padded = fixture_bytes.replace(b"OPTIDX,NIFTY,", b"OPTIDX ,NIFTY  ,").replace(b",CE,", b",CE ,")
    df = parse_legacy_csv(padded, raw)
    assert len(df) == 6
    assert set(df["instrument_type"]) == {"FUT", "CE", "PE"}


def test_parse_legacy_missing_columns_raise(fixture_bytes: bytes, raw: RawFile) -> None:
    broken = fixture_bytes.replace(b"SETTLE_PR", b"SETTLE").replace(b"OPEN_INT", b"OI")
    with pytest.raises(ValueError, match="OPEN_INT, SETTLE_PR"):
        parse_legacy_csv(broken, raw)


def test_parse_udiff_strips_padded_cells(udiff_bytes: bytes, raw: RawFile) -> None:
    padded = udiff_bytes.replace(b",IDO,", b", IDO ,").replace(b",NIFTY,", b",NIFTY ,")
    padded = padded.replace(b",CE,", b",CE ,")
    df = parse_udiff(padded, raw)
    assert len(df) == 6
    assert set(df["instrument_type"]) == {"FUT", "CE", "PE"}


def test_parse_udiff_missing_columns_raise(udiff_bytes: bytes, raw: RawFile) -> None:
    broken = udiff_bytes.replace(b"UndrlygPric", b"Underlying")
    with pytest.raises(ValueError, match="UndrlygPric"):
        parse_udiff(broken, raw)
