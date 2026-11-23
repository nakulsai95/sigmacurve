"""Shared final step of the daily_bars parsers: provenance columns and column order."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from sigmacurve.data.schema import DAILY_BARS_COLUMNS, DATA_VERSION
from sigmacurve.data.store import RawFile


def finish_curated(out: pd.DataFrame, source: str, raw: RawFile) -> pd.DataFrame:
    """Add provenance columns and return the frame in ``DAILY_BARS_COLUMNS`` order."""
    out["source"] = source
    out["ingested_at"] = datetime.now(UTC)
    out["data_version"] = DATA_VERSION
    out["raw_file_id"] = raw.id
    return out.loc[:, list(DAILY_BARS_COLUMNS)].reset_index(drop=True)
