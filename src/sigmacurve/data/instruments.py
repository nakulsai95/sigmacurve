"""Contract master derived from daily bars and the exchange lot-size history.

A contract that trades across a lot-size revision is split into one row per lot size, so
``first_seen``/``last_seen`` describe the span under each lot size.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from sigmacurve.data.schema import DATA_VERSION, INSTRUMENTS_COLUMNS

DEFAULT_LOT_SIZES_PATH = Path(__file__).resolve().parents[3] / "config" / "lot_sizes.yaml"

_KEY = ["symbol", "instrument_type", "expiry", "strike", "lot_size"]


def load_lot_sizes(path: Path | None = None) -> pd.DataFrame:
    """Load lot-size history as ``symbol, effective_from, lot_size`` sorted by symbol, date."""
    with (path or DEFAULT_LOT_SIZES_PATH).open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    rows = [
        {
            "symbol": symbol,
            "effective_from": e["effective_from"]
            if isinstance(e["effective_from"], date)
            else date.fromisoformat(str(e["effective_from"])),
            "lot_size": int(e["lot_size"]),
        }
        for symbol, entries in raw["lot_sizes"].items()
        for e in entries
    ]
    df = pd.DataFrame(rows, columns=["symbol", "effective_from", "lot_size"])
    return df.sort_values(["symbol", "effective_from"], ignore_index=True)


def _lot_size_for(symbol: str, ts: pd.Series, lot_sizes: pd.DataFrame) -> pd.Series:
    """Latest lot size with ``effective_from <= ts`` for each bar of one symbol."""
    hist = lot_sizes[lot_sizes["symbol"] == symbol].sort_values("effective_from")
    if hist.empty:
        raise ValueError(f"no lot-size history for {symbol}")
    starts = pd.to_datetime(hist["effective_from"]).to_numpy()
    idx = np.searchsorted(starts, pd.to_datetime(ts).to_numpy(), side="right") - 1
    if (idx < 0).any():
        earliest = hist["effective_from"].iloc[0]
        raise ValueError(
            f"{symbol} bar on {ts[idx < 0].min()} predates earliest lot-size entry {earliest}"
        )
    return pd.Series(hist["lot_size"].to_numpy()[idx], index=ts.index)


def build_instruments(daily_bars: pd.DataFrame, lot_sizes: pd.DataFrame) -> pd.DataFrame:
    """Derive the contract master (one row per contract and lot size) from daily bars."""
    bars = daily_bars[daily_bars["instrument_type"] != "IDX"]
    if bars.empty:
        return pd.DataFrame(columns=list(INSTRUMENTS_COLUMNS))
    bars = bars[["ts", "symbol", "instrument_type", "expiry", "strike"]].copy()
    bars["lot_size"] = 0
    for symbol in bars["symbol"].unique():
        mask = bars["symbol"] == symbol
        bars.loc[mask, "lot_size"] = _lot_size_for(symbol, bars.loc[mask, "ts"], lot_sizes)
    out = (
        bars.groupby(_KEY, dropna=False, sort=True)["ts"]
        .agg(first_seen="min", last_seen="max")
        .reset_index()
    )
    out["lot_size"] = out["lot_size"].astype("int64")
    out["source"] = "derived:daily_bars"
    out["ingested_at"] = datetime.now(UTC)
    out["data_version"] = DATA_VERSION
    out["raw_file_id"] = ""
    return out[list(INSTRUMENTS_COLUMNS)]
