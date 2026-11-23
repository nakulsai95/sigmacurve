"""Command line: ``python -m sigmacurve.data ingest|instruments``."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from sigmacurve.data.ingest import ingest_range, rebuild_instruments
from sigmacurve.data.settings import Settings
from sigmacurve.data.store import DataStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m sigmacurve.data")
    sub = parser.add_subparsers(dest="command", required=True)
    ingest = sub.add_parser("ingest", help="download and curate NSE index and F&O files")
    ingest.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    ingest.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    instruments = sub.add_parser("instruments", help="rebuild the contract master")
    for p in (ingest, instruments):
        p.add_argument("--root", type=Path, default=None, help="data root (default: settings)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = DataStore(args.root if args.root is not None else Settings().data_root)
    if args.command == "ingest":
        results = ingest_range(store, args.start, args.end)
        counts = Counter(r.status for r in results)
        print("summary: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    else:
        print(f"instruments: {rebuild_instruments(store)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
