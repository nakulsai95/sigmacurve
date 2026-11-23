"""Contract master: lot-size-aware instrument derivation from daily bars."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from sigmacurve.data.instruments import build_instruments, load_lot_sizes
from sigmacurve.data.schema import DATA_VERSION, INSTRUMENTS_COLUMNS


def bars_for_contract(
    ts: list[date],
    strike: float = 24000.0,
    instrument_type: str = "CE",
    expiry: date = date(2025, 11, 27),
) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": ts,
            "symbol": "NIFTY",
            "instrument_type": instrument_type,
            "expiry": expiry,
            "strike": strike,
            "close": 100.0,
        }
    )


def lots(*entries: tuple[date, int], symbol: str = "NIFTY") -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": symbol,
            "effective_from": [e[0] for e in entries],
            "lot_size": [e[1] for e in entries],
        }
    )


def default_lots() -> pd.DataFrame:
    return lots((date(2015, 1, 1), 25))


def test_lot_size_change_splits_contract_into_two_rows() -> None:
    bars = bars_for_contract(ts=[date(2025, 10, 1), date(2025, 11, 3)])
    out = build_instruments(bars, lots((date(2015, 1, 1), 25), (date(2025, 11, 1), 75)))
    assert len(out) == 2
    assert sorted(out["lot_size"]) == [25, 75]
    assert out.loc[out["lot_size"] == 25, "last_seen"].iloc[0] == date(2025, 10, 1)


def test_index_rows_are_excluded() -> None:
    idx = bars_for_contract(ts=[date(2025, 10, 1)], instrument_type="IDX")
    out = build_instruments(idx, default_lots())
    assert out.empty
    assert list(out.columns) == list(INSTRUMENTS_COLUMNS)


def test_contract_over_three_days_is_one_row_with_first_and_last_seen() -> None:
    days = [date(2025, 10, 3), date(2025, 10, 1), date(2025, 10, 2)]
    out = build_instruments(bars_for_contract(ts=days), default_lots())
    assert len(out) == 1
    row = out.iloc[0]
    assert row["first_seen"] == date(2025, 10, 1)
    assert row["last_seen"] == date(2025, 10, 3)
    assert row["lot_size"] == 25
    assert row["source"] == "derived:daily_bars"
    assert row["data_version"] == DATA_VERSION
    assert row["raw_file_id"] == ""
    assert list(out.columns) == list(INSTRUMENTS_COLUMNS)


def test_different_strikes_are_separate_rows() -> None:
    bars = pd.concat(
        [
            bars_for_contract([date(2025, 10, 1)], strike=24000.0),
            bars_for_contract([date(2025, 10, 1)], strike=24100.0),
        ],
        ignore_index=True,
    )
    out = build_instruments(bars, default_lots())
    assert sorted(out["strike"]) == [24000.0, 24100.0]


def test_futures_with_nan_strike_are_kept() -> None:
    fut = bars_for_contract(
        [date(2025, 10, 1), date(2025, 10, 2)], strike=float("nan"), instrument_type="FUT"
    )
    out = build_instruments(fut, default_lots())
    assert len(out) == 1
    assert out.iloc[0]["instrument_type"] == "FUT"
    assert pd.isna(out.iloc[0]["strike"])


def test_future_and_option_with_same_expiry_stay_separate() -> None:
    bars = pd.concat(
        [
            bars_for_contract([date(2025, 10, 1)], strike=float("nan"), instrument_type="FUT"),
            bars_for_contract([date(2025, 10, 1)], instrument_type="CE"),
        ],
        ignore_index=True,
    )
    out = build_instruments(bars, default_lots())
    assert sorted(out["instrument_type"]) == ["CE", "FUT"]


def test_effective_date_boundary_is_inclusive() -> None:
    bars = bars_for_contract([date(2025, 10, 31), date(2025, 11, 1)])
    out = build_instruments(bars, lots((date(2015, 1, 1), 25), (date(2025, 11, 1), 75)))
    old = out[out["lot_size"] == 25].iloc[0]
    new = out[out["lot_size"] == 75].iloc[0]
    assert old["last_seen"] == date(2025, 10, 31)
    assert new["first_seen"] == date(2025, 11, 1)


def test_each_symbol_uses_its_own_lot_history() -> None:
    nifty = bars_for_contract([date(2025, 10, 1)])
    bank = bars_for_contract([date(2025, 10, 1)]).assign(symbol="BANKNIFTY")
    table = pd.concat(
        [
            lots((date(2015, 1, 1), 25)),
            lots((date(2015, 1, 1), 15), (date(2025, 12, 1), 30), symbol="BANKNIFTY"),
        ],
        ignore_index=True,
    )
    out = build_instruments(pd.concat([nifty, bank], ignore_index=True), table)
    got = dict(zip(out["symbol"], out["lot_size"], strict=True))
    assert got == {"NIFTY": 25, "BANKNIFTY": 15}


def test_symbol_missing_from_lot_table_raises() -> None:
    bars = bars_for_contract([date(2025, 10, 1)]).assign(symbol="FINNIFTY")
    with pytest.raises(ValueError, match="FINNIFTY"):
        build_instruments(bars, default_lots())


def test_bar_before_earliest_lot_entry_raises() -> None:
    bars = bars_for_contract([date(2014, 12, 31)])
    with pytest.raises(ValueError, match="NIFTY"):
        build_instruments(bars, default_lots())


def test_default_lot_sizes_file_loads() -> None:
    df = load_lot_sizes()
    nifty = df[df["symbol"] == "NIFTY"]
    assert not nifty.empty
    assert (nifty["lot_size"] > 0).all()
    assert nifty["effective_from"].is_monotonic_increasing
    assert nifty["effective_from"].is_unique
