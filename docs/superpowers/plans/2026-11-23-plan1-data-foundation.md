# Plan 1: Data Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Daily NIFTY futures, options and index history from 2015-01-01 to today on disk, in a provenance-carrying Parquet store, with a coverage report that shows zero missing trading days.

**Architecture:** Raw NSE files are stored byte-for-byte under `raw/` and never overwritten. Parsers map both bhavcopy formats to one curated schema and write Parquet under `curated/`, queried through DuckDB. Every curated row carries `source`, `ingested_at`, `data_version` and `raw_file_id`. A trading calendar and a quality module turn "what is on disk" into "what is missing".

**Tech Stack:** Python 3.11, pandas, pyarrow, duckdb, httpx, pyyaml, pydantic-settings. Tests with pytest and httpx MockTransport. No network in tests.

**Spec:** `docs/superpowers/specs/2026-11-23-year1-research-platform-design.md` (sections Data layer, Data quality definitions, Constraints).

## Global Constraints

- Python `>=3.11`; ruff (line length 100, rules E,F,I,B,UP,N) and mypy strict must pass on every commit.
- Import direction from decision 0002: `data` imports nothing from `features` or `state`.
- Data root from `SIGMACURVE_DATA_ROOT`; default `D:/sigmacurve-data`. Never inside the repo.
- Raw files are never overwritten. Writing different bytes to an existing raw path is an error.
- Missing trading days are listed, never filled.
- Daily history target: 2015-01-01 to today. Legacy CSV bhavcopy up to 2026-06-30; UDiFF from 2026-07-01.
- Year-1 symbol: NIFTY only, but `symbol` is a column everywhere.
- CI runs on fixtures only; nothing in `tests/` touches the network or the real data root.
- Commit message trailer on every commit: `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

## Review Focus

1. A bhavcopy file for a holiday (NSE sometimes serves an empty or 404 page): the downloader must raise `BhavcopyUnavailable`, and ingest must record the day as "source unavailable" rather than crash or write an empty Parquet. Test in Task 5 and Task 8.
2. Re-running ingest for a day already ingested must not duplicate rows. Test in Task 8.
3. A legacy CSV row with `STRIKE_PR = 0` and `OPTION_TYP = XX` is a future, not an option; strike must be stored as NaN for futures, not 0. Test in Task 3.
4. A lot-size change mid-history must produce two instrument rows with disjoint date ranges, not one row with the latest lot. Test in Task 7.
5. The calendar must treat a weekday NSE holiday as non-trading so it is not reported as missing. Test in Task 2 and Task 9.

---

## File structure

```
src/sigmacurve/data/
  settings.py        Settings (data_root, secrets_dir) from env
  store.py           DataStore: raw write/read, curated write, DuckDB query
  schema.py          Curated column lists and dtypes, DATA_VERSION
  calendar.py        NSE trading calendar from config/nse_holidays.yaml
  nse_download.py    HTTP fetch of bhavcopy and index files, retries
  nse_bhavcopy.py    parse_legacy_csv, parse_udiff -> curated daily_bars rows
  nse_index.py       parse_index_csv -> curated daily_bars rows (IDX)
  instruments.py     build_instruments from daily_bars
  ingest.py          ingest_day, ingest_range, CLI
  quality.py         missing_trading_days, write quality rows
config/nse_holidays.yaml
tests/data/
  fixtures/          tiny real-shaped files, NIFTY rows only
  test_store.py test_calendar.py test_bhavcopy.py test_download.py
  test_index.py test_instruments.py test_ingest.py test_quality.py
```

---

### Task 1: Settings and DataStore

**Files:**
- Modify: `pyproject.toml` (add `pyarrow>=16`, `duckdb>=1.0`, `httpx>=0.27`, `pyyaml>=6`, `pydantic-settings>=2.2` to `dependencies`; add `types-PyYAML` to dev)
- Create: `src/sigmacurve/data/settings.py`, `src/sigmacurve/data/store.py`, `src/sigmacurve/data/schema.py`
- Test: `tests/data/__init__.py`, `tests/data/test_store.py`

**Interfaces:**
- Produces:
  - `Settings(BaseSettings)` with `data_root: Path = Path("D:/sigmacurve-data")`, `secrets_dir: Path`, env prefix `SIGMACURVE_`.
  - `@dataclass(frozen=True) RawFile(id: str, path: Path, source: str, filename: str)` where `id` is the SHA-256 hex of the bytes.
  - `class DataStore:`
    - `__init__(self, root: Path)`
    - `write_raw(self, source: str, day: date, filename: str, content: bytes) -> RawFile`; path `raw/<source>/<yyyy>/<mm>/<filename>`; same bytes twice is a no-op returning the same `RawFile`; different bytes raises `RawFileConflict`.
    - `read_raw(self, raw: RawFile) -> bytes`
    - `write_curated(self, table: str, frame: pd.DataFrame) -> Path`; partitions by `ts` year and month into `curated/<table>/<yyyy>/<mm>/part-<raw_file_id[:12]>.parquet`; refuses frames missing any column in `schema.REQUIRED_COLUMNS`.
    - `query(self, sql: str) -> pd.DataFrame`; DuckDB with a view per curated table (`read_parquet('curated/<table>/**/*.parquet', union_by_name=true)`); tables with no files produce an empty view.
  - `schema.DATA_VERSION = "2026.11"`, `schema.REQUIRED_COLUMNS = ("source", "ingested_at", "data_version", "raw_file_id")`, `schema.DAILY_BARS_COLUMNS` (see Task 3).

- [ ] **Step 1: Write failing tests**

```python
def test_write_raw_same_bytes_is_idempotent(tmp_path):
    store = DataStore(tmp_path)
    a = store.write_raw("nse_bhavcopy", date(2025, 1, 2), "fo02JAN2025bhav.csv.zip", b"abc")
    b = store.write_raw("nse_bhavcopy", date(2025, 1, 2), "fo02JAN2025bhav.csv.zip", b"abc")
    assert a == b
    assert a.id == hashlib.sha256(b"abc").hexdigest()
    assert a.path == tmp_path / "raw" / "nse_bhavcopy" / "2025" / "01" / "fo02JAN2025bhav.csv.zip"


def test_write_raw_different_bytes_raises(tmp_path):
    store = DataStore(tmp_path)
    store.write_raw("nse_bhavcopy", date(2025, 1, 2), "f.zip", b"abc")
    with pytest.raises(RawFileConflict):
        store.write_raw("nse_bhavcopy", date(2025, 1, 2), "f.zip", b"abd")


def test_write_curated_requires_provenance_columns(tmp_path):
    store = DataStore(tmp_path)
    with pytest.raises(ValueError, match="raw_file_id"):
        store.write_curated("daily_bars", pd.DataFrame({"ts": [date(2025, 1, 2)]}))


def test_query_reads_back_curated_rows(tmp_path):
    store = DataStore(tmp_path)
    frame = minimal_daily_bars_frame()  # helper in test: one NIFTY FUT row, all required columns
    store.write_curated("daily_bars", frame)
    out = store.query("select count(*) as n from daily_bars")
    assert int(out["n"][0]) == 1


def test_query_on_empty_table_returns_no_rows(tmp_path):
    store = DataStore(tmp_path)
    assert store.query("select * from daily_bars").empty
```

- [ ] **Step 2: Run to verify failure**

Run: `pytest tests/data/test_store.py -v`
Expected: FAIL, `ModuleNotFoundError: sigmacurve.data.store`

- [ ] **Step 3: Add dependencies, install, implement `settings.py`, `schema.py`, `store.py` with the signatures above**

Empty-table views: create the view from an empty DataFrame with `DAILY_BARS_COLUMNS` when the glob matches nothing.

- [ ] **Step 4: Run tests, ruff, mypy**

Run: `pytest tests/data/test_store.py -v && ruff check . && mypy`
Expected: all pass

- [ ] **Step 5: Commit** `feat(data): settings, provenance-carrying DataStore`

---

### Task 2: NSE trading calendar

**Files:**
- Create: `config/nse_holidays.yaml`, `src/sigmacurve/data/calendar.py`
- Test: `tests/data/test_calendar.py`

**Interfaces:**
- Produces: `is_trading_day(day: date) -> bool`, `trading_days(start: date, end: date) -> list[date]` (inclusive), `load_holidays(path: Path | None = None) -> frozenset[date]`.
- `config/nse_holidays.yaml`: `holidays: {2015: [...], ..., 2026: [...]}` as ISO dates. Populate 2015 to 2026 from NSE's published trading holiday lists; each year's list is a comment-referenced URL.

- [ ] **Step 1: Write failing tests**

```python
def test_weekend_is_not_trading_day():
    assert not is_trading_day(date(2026, 1, 24))  # Saturday


def test_republic_day_is_not_trading_day():
    assert not is_trading_day(date(2026, 1, 26))  # Monday, NSE holiday


def test_ordinary_monday_is_trading_day():
    assert is_trading_day(date(2026, 1, 19))


def test_trading_days_excludes_weekends_and_holidays():
    days = trading_days(date(2026, 1, 23), date(2026, 1, 27))
    assert days == [date(2026, 1, 23), date(2026, 1, 27)]
```

- [ ] **Step 2: Run, expect FAIL** `pytest tests/data/test_calendar.py -v`
- [ ] **Step 3: Implement; the YAML loads once via `functools.lru_cache`**
- [ ] **Step 4: Run tests, ruff, mypy; expect pass**
- [ ] **Step 5: Commit** `feat(data): NSE trading calendar 2015-2026`

---

### Task 3: Legacy bhavcopy CSV parser

**Files:**
- Modify: `src/sigmacurve/data/schema.py` (add `DAILY_BARS_COLUMNS`)
- Create: `src/sigmacurve/data/nse_bhavcopy.py`, `tests/data/fixtures/fo02JAN2025bhav.csv` (12 lines: header, 2 NIFTY FUT rows, 4 NIFTY CE/PE rows, 1 BANKNIFTY row, rest other symbols; copied from a real file, values intact)
- Test: `tests/data/test_bhavcopy.py`

**Interfaces:**
- `DAILY_BARS_COLUMNS = ("ts", "symbol", "instrument_type", "expiry", "strike", "open", "high", "low", "close", "settle", "volume", "open_interest", "change_in_oi", "underlying_close", "source", "ingested_at", "data_version", "raw_file_id")`. `instrument_type` in `{"FUT", "CE", "PE", "IDX"}`. `strike` is float NaN for FUT and IDX. `expiry` is NaT for IDX. `ts` is `date`.
- Produces: `parse_legacy_csv(content: bytes, raw: RawFile, *, symbols: tuple[str, ...] = ("NIFTY",)) -> pd.DataFrame` with exactly `DAILY_BARS_COLUMNS`. Legacy column map: `INSTRUMENT` (FUTIDX/OPTIDX), `SYMBOL`, `EXPIRY_DT` (`%d-%b-%Y`), `STRIKE_PR`, `OPTION_TYP` (CE/PE/XX), `OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,OPEN_INT,CHG_IN_OI,TIMESTAMP`. `volume` = `CONTRACTS`. `underlying_close` NaN here (joined later from IDX rows in Task 8). `source = "nse_bhavcopy_legacy"`.
- Legacy CSV files arrive zipped: `unzip_single(content: bytes) -> bytes` returns the one member.

- [ ] **Step 1: Write failing tests**

```python
def test_parse_legacy_keeps_only_requested_symbols(fixture_bytes, raw):
    df = parse_legacy_csv(fixture_bytes, raw)
    assert set(df["symbol"]) == {"NIFTY"}
    assert len(df) == 6

def test_parse_legacy_future_has_nan_strike(fixture_bytes, raw):
    df = parse_legacy_csv(fixture_bytes, raw)
    fut = df[df["instrument_type"] == "FUT"]
    assert fut["strike"].isna().all()
    assert fut["expiry"].notna().all()

def test_parse_legacy_option_row_values(fixture_bytes, raw):
    df = parse_legacy_csv(fixture_bytes, raw)
    row = df[(df["instrument_type"] == "CE") & (df["strike"] == 24000.0)].iloc[0]
    assert row["ts"] == date(2025, 1, 2)
    assert row["open_interest"] == <value from fixture>
    assert row["raw_file_id"] == raw.id
    assert row["data_version"] == DATA_VERSION

def test_parse_legacy_column_set_is_exact(fixture_bytes, raw):
    assert tuple(parse_legacy_csv(fixture_bytes, raw).columns) == DAILY_BARS_COLUMNS
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Create fixture from a real file (download once by hand, keep 12 lines), implement parser**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): legacy F&O bhavcopy parser`

---

### Task 4: UDiFF bhavcopy parser

**Files:**
- Modify: `src/sigmacurve/data/nse_bhavcopy.py`
- Create: `tests/data/fixtures/BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv` (same 12-line shape, from a real July 2026 file)
- Test: `tests/data/test_bhavcopy.py`

**Interfaces:**
- Produces: `parse_udiff(content: bytes, raw: RawFile, *, symbols=("NIFTY",)) -> pd.DataFrame`, same output contract as `parse_legacy_csv`. Known UDiFF columns: `TradDt, FinInstrmTp (IDF=index future, IDO=index option), TckrSymb, XpryDt, StrkPric, OptnTp, OpnPric, HghPric, LwPric, ClsPric, SttlmPric, TtlTradgVol, OpnIntrst, ChngInOpnIntrst, UndrlygPric`. `source = "nse_bhavcopy_udiff"`.
- Produces: `parse_bhavcopy(content: bytes, raw: RawFile, day: date) -> pd.DataFrame` dispatching on `day < date(2026, 7, 1)`.
- The first step is to download one real post-July-2026 file and confirm the column names against the list above; if NSE's final DAT layout differs, update the map in code and this plan's list, not the tests' expected values.

- [ ] **Step 1: Write failing tests** (mirror Task 3's four tests for the UDiFF fixture, plus)

```python
def test_dispatch_by_date(legacy_bytes, udiff_bytes, raw):
    assert (
        parse_bhavcopy(legacy_bytes, raw, date(2026, 6, 30))["source"].iloc[0]
        == "nse_bhavcopy_legacy"
    )
    assert (
        parse_bhavcopy(udiff_bytes, raw, date(2026, 7, 1))["source"].iloc[0] == "nse_bhavcopy_udiff"
    )
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Fetch one real file by hand, build fixture, implement**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): UDiFF bhavcopy parser and date dispatch`

---

### Task 5: NSE downloader

**Files:**
- Create: `src/sigmacurve/data/nse_download.py`
- Test: `tests/data/test_download.py`

**Interfaces:**
- Produces:
  - `class BhavcopyUnavailable(Exception)` with `.day` and `.status`.
  - `bhavcopy_url(day: date) -> tuple[str, str]` returning `(url, filename)`. Legacy: `https://nsearchives.nseindia.com/content/historical/DERIVATIVES/<YYYY>/<MON>/fo<DD><MON><YYYY>bhav.csv.zip`. UDiFF: `https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000.csv.zip`.
  - `fetch_bhavcopy(day: date, *, client: httpx.Client | None = None) -> bytes`; browser-like `User-Agent` and `Accept` headers; retries 3 times with 2, 4, 8 second back-off on 5xx and connection errors; raises `BhavcopyUnavailable` on 404 or a 200 body shorter than 200 bytes.
  - `index_history_url(symbol: str, start: date, end: date) -> str` for NSE's index history API; `fetch_index_history(symbol, start, end, *, client=None) -> bytes`.

- [ ] **Step 1: Write failing tests** using `httpx.MockTransport`

```python
def test_legacy_url_shape():
    url, name = bhavcopy_url(date(2025, 1, 2))
    assert url.endswith("/DERIVATIVES/2025/JAN/fo02JAN2025bhav.csv.zip")
    assert name == "fo02JAN2025bhav.csv.zip"


def test_udiff_url_shape():
    url, _ = bhavcopy_url(date(2026, 7, 3))
    assert url.endswith("/BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv.zip")


def test_404_raises_unavailable():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(BhavcopyUnavailable):
        fetch_bhavcopy(date(2025, 1, 26), client=client)


def test_retries_then_succeeds(monkeypatch):
    calls = []

    def handler(r):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, content=b"x" * 300)

    monkeypatch.setattr("sigmacurve.data.nse_download._sleep", lambda s: None)
    out = fetch_bhavcopy(
        date(2025, 1, 2), client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert out == b"x" * 300 and len(calls) == 3
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement; `_sleep = time.sleep` as a module attribute so tests can stub it**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): NSE bhavcopy and index downloader with retries`

---

### Task 6: Index history parser

**Files:**
- Create: `src/sigmacurve/data/nse_index.py`, `tests/data/fixtures/nifty50_index_2025-01.csv` (5 rows), `tests/data/fixtures/india_vix_2025-01.csv` (5 rows)
- Test: `tests/data/test_index.py`

**Interfaces:**
- Produces: `parse_index_csv(content: bytes, raw: RawFile, *, symbol: str) -> pd.DataFrame` with `DAILY_BARS_COLUMNS`, `instrument_type = "IDX"`, `expiry` NaT, `strike` NaN, `volume` and `open_interest` NaN, `settle = close`, `source = "nse_index"`. `symbol` is `"NIFTY"` or `"INDIAVIX"`.

- [ ] **Step 1: Write failing tests**

```python
def test_index_rows_are_idx_type(nifty_bytes, raw):
    df = parse_index_csv(nifty_bytes, raw, symbol="NIFTY")
    assert (df["instrument_type"] == "IDX").all() and len(df) == 5
    assert df["expiry"].isna().all() and df["strike"].isna().all()

def test_index_close_value(nifty_bytes, raw):
    df = parse_index_csv(nifty_bytes, raw, symbol="NIFTY")
    assert df.loc[df["ts"] == date(2025, 1, 2), "close"].iloc[0] == <value from fixture>
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): NSE index history parser`

---

### Task 7: Contract master

**Files:**
- Create: `src/sigmacurve/data/instruments.py`
- Modify: `src/sigmacurve/data/schema.py` (add `INSTRUMENTS_COLUMNS = ("symbol", "instrument_type", "expiry", "strike", "lot_size", "first_seen", "last_seen", "source", "ingested_at", "data_version", "raw_file_id")`)
- Test: `tests/data/test_instruments.py`

**Interfaces:**
- Produces: `build_instruments(daily_bars: pd.DataFrame, lot_sizes: pd.DataFrame) -> pd.DataFrame`. `lot_sizes` has columns `symbol, effective_from, lot_size` loaded from `config/lot_sizes.yaml` by `load_lot_sizes(path=None)`. One row per `(symbol, instrument_type, expiry, strike, lot_size)`; `first_seen` and `last_seen` are the min and max `ts` the contract traded under that lot size.
- `config/lot_sizes.yaml`: NIFTY lot-size history (75 from 2015, then NSE's later revisions; record each with its NSE circular date as a comment).

- [ ] **Step 1: Write failing tests**

```python
def test_lot_size_change_splits_contract_into_two_rows():
    bars = bars_for_contract(ts=[date(2025, 10, 1), date(2025, 11, 3)])  # same CE 24000 contract
    lots = pd.DataFrame(
        {
            "symbol": ["NIFTY", "NIFTY"],
            "effective_from": [date(2015, 1, 1), date(2025, 11, 1)],
            "lot_size": [25, 75],
        }
    )
    out = build_instruments(bars, lots)
    assert len(out) == 2
    assert sorted(out["lot_size"]) == [25, 75]
    assert out.loc[out["lot_size"] == 25, "last_seen"].iloc[0] == date(2025, 10, 1)


def test_index_rows_are_excluded():
    out = build_instruments(idx_only_bars(), default_lots())
    assert out.empty
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): contract master with lot-size history`

---

### Task 8: Ingest command

**Files:**
- Create: `src/sigmacurve/data/ingest.py`, `src/sigmacurve/data/__main__.py` (argparse CLI: `python -m sigmacurve.data ingest --from 2015-01-01 --to 2025-12-31 [--root PATH]`)
- Test: `tests/data/test_ingest.py`

**Interfaces:**
- Consumes: Tasks 1 to 7.
- Produces:
  - `@dataclass IngestResult(day: date, status: Literal["ingested", "already_present", "unavailable", "not_trading_day"], rows: int, raw_file_id: str | None)`.
  - `ingest_fo_day(store: DataStore, day: date, *, fetch=fetch_bhavcopy) -> IngestResult`: skip non-trading days; fetch; `write_raw`; if the raw file id already has a curated partition, return `already_present`; parse; join `underlying_close` from the NIFTY IDX close for that day if present in the store; `write_curated("daily_bars", ...)`.
  - `ingest_index_month(store, symbol, year, month, *, fetch=fetch_index_history) -> IngestResult`.
  - `ingest_range(store, start, end, *, log=print) -> list[IngestResult]`: index first, then F&O per day; on `BhavcopyUnavailable` returns `unavailable` and continues.
  - `rebuild_instruments(store) -> int` reads all `daily_bars`, writes `instruments`.

- [ ] **Step 1: Write failing tests** (fetch stubs return fixture bytes)

```python
def test_ingest_day_writes_raw_and_curated(tmp_store, legacy_fixture):
    r = ingest_fo_day(tmp_store, date(2025, 1, 2), fetch=lambda d, **k: legacy_fixture)
    assert r.status == "ingested" and r.rows == 6
    assert int(tmp_store.query("select count(*) n from daily_bars")["n"][0]) == 6


def test_ingest_day_twice_does_not_duplicate(tmp_store, legacy_fixture):
    ingest_fo_day(tmp_store, date(2025, 1, 2), fetch=lambda d, **k: legacy_fixture)
    r = ingest_fo_day(tmp_store, date(2025, 1, 2), fetch=lambda d, **k: legacy_fixture)
    assert r.status == "already_present"
    assert int(tmp_store.query("select count(*) n from daily_bars")["n"][0]) == 6


def test_unavailable_day_is_recorded_not_raised(tmp_store):
    def boom(d, **k):
        raise BhavcopyUnavailable(d, 404)

    r = ingest_fo_day(tmp_store, date(2025, 1, 2), fetch=boom)
    assert r.status == "unavailable" and r.rows == 0


def test_non_trading_day_is_skipped(tmp_store):
    assert ingest_fo_day(tmp_store, date(2026, 1, 26)).status == "not_trading_day"
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement ingest and the CLI**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): idempotent ingest command`

---

### Task 9: Data quality

**Files:**
- Create: `src/sigmacurve/data/quality.py`
- Modify: `src/sigmacurve/data/schema.py` (add `DATA_QUALITY_COLUMNS = ("ts", "symbol", "source", "check", "detail", "source_ingested_at", "ingested_at", "data_version", "raw_file_id")`; `raw_file_id` may be `""` for absence rows)
- Modify: `src/sigmacurve/data/__main__.py` (add `quality --from --to`)
- Test: `tests/data/test_quality.py`

**Interfaces:**
- Produces:
  - `missing_trading_days(store: DataStore, symbol: str, instrument_type: str, start: date, end: date) -> list[date]` using the calendar from Task 2.
  - `write_quality_report(store, start, end) -> pd.DataFrame` writing rows with `check = "missing_day"` for each missing day per `(symbol, instrument_type)` in `{("NIFTY","IDX"), ("NIFTY","FUT"), ("INDIAVIX","IDX")}`, and returning the frame.
  - `coverage_summary(store, start, end) -> dict[str, int]` with keys `trading_days`, `days_with_fut`, `days_with_idx`, `missing_fut`, `missing_idx`. Step 1 of the spec is done when `missing_fut == 0` and `missing_idx == 0` for 2015-01-01 to today.

- [ ] **Step 1: Write failing tests**

```python
def test_missing_days_respects_calendar(tmp_store):
    # bars present on 2026-01-23 and 2026-01-27 only; 24, 25 weekend; 26 holiday
    seed_fut_days(tmp_store, [date(2026, 1, 23), date(2026, 1, 27)])
    assert missing_trading_days(
        tmp_store, "NIFTY", "FUT", date(2026, 1, 23), date(2026, 1, 28)
    ) == [date(2026, 1, 28)]


def test_quality_report_rows(tmp_store):
    seed_fut_days(tmp_store, [date(2026, 1, 23)])
    rep = write_quality_report(tmp_store, date(2026, 1, 23), date(2026, 1, 27))
    assert set(rep["check"]) == {"missing_day"}
    assert date(2026, 1, 27) in set(rep["ts"])
    assert not tmp_store.query("select * from data_quality").empty
```

- [ ] **Step 2: Run, expect FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: Run tests, ruff, mypy; pass**
- [ ] **Step 5: Commit** `feat(data): missing-day quality checks and coverage summary`

---

### Task 10: Full backfill (manual verification, Nakul's machine)

No code. Run on the machine holding the data root:

```powershell
$env:SIGMACURVE_DATA_ROOT = "D:\sigmacurve-data"
python -m sigmacurve.data ingest --from 2015-01-01 --to 2026-11-23
python -m sigmacurve.data quality --from 2015-01-01 --to 2026-11-23
```

Expected: the quality command prints `missing_fut: 0` and `missing_idx: 0`. Every non-zero count becomes a row in the Notion Open Questions database before the plan is called done. Commit nothing from this step; the data root is outside the repo.

Then: amend decision 0002 with `docs/decisions/0003-api-active-in-year-1.md` (one page: `api` is a read-only research API in year 1; recommendation service role stays year 2) and update `README.md` "Where things live" with the data root and the ingest commands. Commit `docs: decision 0003 and data commands`.

---

## Plans 2 to 5 (scoped, written when plan 1 lands)

| Plan | Scope | Owner | Depends on |
|---|---|---|---|
| 2. Live capture | `data.nse_chain` poller, `data.kite` (login command, candles, websocket), `data.chain_capture` combiner, `option_chain` and `intraday_bars` tables, `deploy/` for a Debian host with cron, "kite: missing" quality rows | Claude | Plan 1; Nakul creates the host and the Kite app |
| 3. Features and labels | Trend, momentum, volatility, absorption, structure features; Black-Scholes IV with `calc_version`; `config/labels.yaml`; rule-based labeller; majority and persistence baselines; `feature_snapshots` and `state_labels` tables; `sigmacurve recompute` | Claude | Plan 1 (daily), Plan 2 (absorption, IV) |
| 4. API contract | Pydantic models for every endpoint, stub FastAPI app on fixtures, `api/openapi.json` committed, decision 0003 | Claude (contract first, then routers against the real store) | Plan 3 signatures |
| 5. Console | `web/` React + TypeScript + Vite, generated client, screens Timeline, Explain, Option chain, Data quality | Claude, one GitHub issue per screen with acceptance criteria and the fixture dataset | Plan 4 `openapi.json` |

Cursor is no longer available, so every plan is Claude's, including the API routers and the console. Plans 4 and 5 are still tracked as GitHub issues carrying the endpoint or screen, the schema it consumes, the acceptance criteria, and the test command.
