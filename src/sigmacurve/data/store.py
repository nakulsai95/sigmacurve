"""Provenance-carrying data store: immutable raw files plus curated Parquet under one root.

Layout under the root:
    raw/<source>/<yyyy>/<mm>/<filename>                       content-addressed by SHA-256
    curated/<table>/[<subdir>/]<yyyy>/<mm>/part-<raw_file_id[:12] or part_id>.parquet

Every curated row must carry the provenance columns in ``schema.REQUIRED_COLUMNS`` so any
number can be traced back to the exact raw bytes it came from.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from sigmacurve.data.schema import (
    CURATED_TABLES,
    DAILY_BARS_COLUMNS,
    DATA_QUALITY_COLUMNS,
    INGEST_LOG_COLUMNS,
    INSTRUMENTS_COLUMNS,
    REQUIRED_COLUMNS,
)

# Columns of the empty view a table gets before any file exists; tables without a fixed
# schema yet get the minimal ts + provenance set.
_EMPTY_VIEW_COLUMNS: dict[str, tuple[str, ...]] = {
    "daily_bars": DAILY_BARS_COLUMNS,
    "instruments": INSTRUMENTS_COLUMNS,
    "data_quality": DATA_QUALITY_COLUMNS,
    "ingest_log": INGEST_LOG_COLUMNS,
}


class RawFileConflict(Exception):  # noqa: N818 - name fixed by the interface
    """A raw file already exists at this path with different bytes."""


@dataclass(frozen=True)
class RawFile:
    id: str  # SHA-256 hex digest of the bytes
    path: Path
    source: str
    filename: str


class DataStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def raw_path(self, source: str, day: date, filename: str) -> Path:
        """Where the raw file for this source, day and filename lives (whether or not it exists)."""
        return self.root / "raw" / source / f"{day.year:04d}" / f"{day.month:02d}" / filename

    def raw_file(self, source: str, day: date, filename: str, content: bytes) -> RawFile:
        """Describe raw bytes (id = SHA-256) without writing them."""
        digest = hashlib.sha256(content).hexdigest()
        return RawFile(
            id=digest, path=self.raw_path(source, day, filename), source=source, filename=filename
        )

    def write_raw(self, source: str, day: date, filename: str, content: bytes) -> RawFile:
        """Store raw bytes. Same bytes again is a no-op; different bytes raise."""
        raw = self.raw_file(source, day, filename, content)
        digest, path = raw.id, raw.path
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise RawFileConflict(f"{path} already exists with different content")
            return raw
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(content)
        os.replace(tmp, path)
        return raw

    def read_raw(self, raw: RawFile) -> bytes:
        return raw.path.read_bytes()

    def has_curated(self, table: str, raw_file_id: str) -> bool:
        """True if curated rows derived from this raw file already exist in the table."""
        _check_table(table)
        directory = self.root / "curated" / table
        return any(directory.glob(f"**/part-{raw_file_id[:12]}.parquet"))

    def write_curated(
        self,
        table: str,
        frame: pd.DataFrame,
        partition_by: str = "ts",
        *,
        part_id: str | None = None,
        subdir: str | None = None,
    ) -> Path:
        """Write a frame as Parquet partitioned by year/month of ``partition_by``.

        Files are named ``part-<raw_file_id[:12]>.parquet`` unless ``part_id`` is given, in
        which case every file is ``part-<part_id>.parquet``. ``subdir`` (one path segment)
        nests the files as ``curated/<table>/<subdir>/YYYY/MM/``. Each file is written to a
        ``.tmp`` sibling and renamed into place, so a crash never leaves a partial Parquet
        file that readers would pick up. Returns the first file path.
        """
        _check_table(table)
        missing = [c for c in (*REQUIRED_COLUMNS, partition_by) if c not in frame.columns]
        if missing:
            raise ValueError(f"curated frame missing required columns: {', '.join(missing)}")
        if frame.empty:
            raise ValueError("refusing to write an empty curated frame")
        if subdir is not None and (
            not subdir or Path(subdir).name != subdir or subdir in {".", ".."}
        ):
            raise ValueError(f"subdir must be a single path segment, got {subdir!r}")
        base = self.root / "curated" / table
        if subdir is not None:
            base = base / subdir
        if frame[partition_by].isna().any():
            n = int(frame[partition_by].isna().sum())
            raise ValueError(f"{n} row(s) have a null partition key {partition_by!r}")
        ts = pd.to_datetime(frame[partition_by])
        months = ts.dt.strftime("%Y/%m")
        if part_id is None:
            names = frame["raw_file_id"].astype(str).str[:12]
        else:
            names = pd.Series(part_id, index=frame.index)
        written: list[Path] = []
        for (month, name), part in frame.groupby([months, names]):
            path = base / str(month) / f"part-{name}.parquet"
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            part.to_parquet(tmp, index=False)
            os.replace(tmp, path)
            written.append(path)
        return written[0]

    def query(self, sql: str, params: Sequence[object] | None = None) -> pd.DataFrame:
        """Run SQL over a view per curated table; tables without files are empty views.

        ``params`` bind to ``?`` placeholders in ``sql``.
        """
        con = duckdb.connect(":memory:")
        try:
            for table in CURATED_TABLES:
                _create_view(con, table, self.root / "curated" / table, "**/*.parquet")
            return con.execute(sql, list(params) if params else None).df()
        finally:
            con.close()

    def query_partition(
        self, table: str, day: date, sql: str, params: Sequence[object] | None = None
    ) -> pd.DataFrame:
        """Like ``query`` but the only view is ``table``, over the one month containing ``day``.

        Reads ``curated/<table>/YYYY/MM/*.parquet`` and nothing else, so the cost does not
        grow with the size of the table.
        """
        _check_table(table)
        directory = self.root / "curated" / table / f"{day.year:04d}" / f"{day.month:02d}"
        con = duckdb.connect(":memory:")
        try:
            _create_view(con, table, directory, "*.parquet")
            return con.execute(sql, list(params) if params else None).df()
        finally:
            con.close()


def _check_table(table: str) -> None:
    if table not in CURATED_TABLES:
        raise ValueError(f"unknown curated table {table!r}; known: {', '.join(CURATED_TABLES)}")


def _sql_string(text: str) -> str:
    """``text`` as a single-quoted SQL string literal."""
    return "'" + text.replace("'", "''") + "'"


def _create_view(con: duckdb.DuckDBPyConnection, table: str, directory: Path, pattern: str) -> None:
    """Create view ``table`` over the Parquet files matching ``pattern`` under ``directory``.

    With no matching files the view is empty but still has the table's columns.
    """
    if any(directory.glob(pattern)):
        glob = _sql_string((directory / pattern).as_posix())
        con.execute(
            f"create view {table} as select * from read_parquet({glob}, union_by_name=true)"
        )
        return
    columns = _EMPTY_VIEW_COLUMNS.get(table, ("ts", *REQUIRED_COLUMNS))
    empty = pd.DataFrame({c: pd.Series(dtype="object") for c in columns})
    con.register(f"_empty_{table}", empty)
    con.execute(f"create view {table} as select * from _empty_{table}")
