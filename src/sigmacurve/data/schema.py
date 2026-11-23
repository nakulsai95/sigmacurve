"""Curated-table schema constants shared by the store, parsers and quality checks."""

from __future__ import annotations

DATA_VERSION = "2026.11"

# Provenance columns every curated row must carry.
REQUIRED_COLUMNS: tuple[str, ...] = ("source", "ingested_at", "data_version", "raw_file_id")

DAILY_BARS_COLUMNS: tuple[str, ...] = (
    "ts",
    "symbol",
    "instrument_type",
    "expiry",
    "strike",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "volume",
    "open_interest",
    "change_in_oi",
    "underlying_close",
    "source",
    "ingested_at",
    "data_version",
    "raw_file_id",
)

INSTRUMENTS_COLUMNS: tuple[str, ...] = (
    "symbol",
    "instrument_type",
    "expiry",
    "strike",
    "lot_size",
    "first_seen",
    "last_seen",
    "source",
    "ingested_at",
    "data_version",
    "raw_file_id",
)

DATA_QUALITY_COLUMNS: tuple[str, ...] = (
    "ts",
    "symbol",
    "source",
    "check",
    "detail",
    "source_ingested_at",
    "ingested_at",
    "data_version",
    "raw_file_id",
)

CURATED_TABLES: tuple[str, ...] = (
    "daily_bars",
    "intraday_bars",
    "option_chain",
    "instruments",
    "feature_snapshots",
    "state_labels",
    "data_quality",
)
