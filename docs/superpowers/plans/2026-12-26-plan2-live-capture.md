# Plan 2: Live Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** From the next trading day after deployment, a Google Cloud VM in Mumbai records the full NIFTY option chain every three minutes, Kite minute candles are loadable on demand, and every missed tick or missing Kite token is a row in `data_quality`.

**Architecture:** Three new data modules behind the existing `DataStore`: `nse_chain` (public chain feed, no login), `kite` (login command, instrument dump, minute candles, websocket depth) and `chain_capture` (one tick = one raw JSON file; end-of-day curation into `option_chain`). The Kite access token is produced on Nakul's laptop by `kite-login` and copied to the VM by a script; the VM has no inbound endpoint. A `deploy/` folder creates and configures the e2-small in `asia-south1` and installs cron entries.

**Tech Stack:** Python 3.11, httpx, pandas, pyarrow, DuckDB, `kiteconnect` (official Zerodha SDK, adds the websocket client), Debian 12 on GCP e2-small, cron, gcloud CLI.

**Spec:** `docs/superpowers/specs/2026-11-23-year1-research-platform-design.md`, sections "Data layer" (Sources, Store, Capture job), "Data quality definitions", "Open items for Nakul". Decisions 0003 and 0004 stand.

## Global Constraints

- Credentials never in the repo, in Slack, in Notion or in chat. `api_key`, `api_secret` and the daily `access_token` live only under `Settings().secrets_dir` (env `SIGMACURVE_SECRETS_DIR`; on the VM `/srv/sigmacurve-secrets`, mode 0600). Claude never reads the values; tests use made-up ones.
- Code never calls a broker order endpoint. The Kite client is constructed read-only in our wrapper; no `place_order`, `modify_order`, `cancel_order` anywhere in `src/`.
- Raw files are never overwritten (`DataStore.write_raw` raises `RawFileConflict` on different bytes). One raw file per capture tick.
- Every curated row carries `source`, `ingested_at`, `data_version`, `raw_file_id` (schema `REQUIRED_COLUMNS`). `DATA_VERSION` stays `"2026.11"`; no existing table changes shape.
- Missed ticks and missing tokens are logged, never filled. No interpolation anywhere.
- NSE: GET only, never HEAD. Reuse `NSE_HEADERS` and `_request_with_retries` from `nse_download.py`. One warm-up GET of `https://www.nseindia.com/` per client to obtain cookies before the chain endpoint.
- Kite rate limits: historical API 3 requests per second, minute candles at most 60 days per request; websocket at most 3000 instruments. Capture scope: expiries within 60 days, strikes within 10 percent of spot.
- Market hours gate: ticks only 09:15 to 15:30 IST on `is_trading_day(day)`. All times stored as UTC `datetime` with tz; IST is `ZoneInfo("Asia/Kolkata")`.
- Tests never touch the network, the real data root or the real secrets dir (`tmp_path` everywhere; httpx calls go through an injected `client` or a `MockTransport`).
- Lint and typing as plan 1: `ruff check`, `ruff format --check`, `mypy` strict, `pytest`, all clean before every commit. Commit messages `type(scope): summary`.
- Host: GCP e2-small, zone `asia-south1-a`, Debian 12, 50 GB `pd-balanced`, timezone `Asia/Kolkata`. Data root `/srv/sigmacurve-data`. Project id and VM name come from `deploy/vm.env`, which is committed with placeholders and edited by Nakul, never with real values from Claude.

## Review Focus

1. NSE chain endpoint returns 401 or an HTML page once cookies expire mid-session: the poller must re-warm once and then record a `capture_gap` row, never store HTML as a tick (Task 3 test `test_html_body_is_rejected`, Task 6 test `test_tick_failure_logs_gap_and_returns`).
2. Kite token file from a previous day: `kite.json` with `token_date` before today must be treated as missing (Task 4 test `test_stale_token_is_missing`), producing a `kite_missing` quality row, not a websocket auth loop.
3. Expiry-day scope: at 15:30 on an expiry day, the expiring contracts must still be captured (filter uses `expiry >= today`), while next day they drop out (Task 6 test `test_scope_keeps_today_expiry`).
4. Clock drift and cron overlap: two ticks in the same minute must produce two raw files with different names, never a `RawFileConflict` crash (Task 6 test `test_two_ticks_same_minute_do_not_collide`).
5. End-of-day curation run twice: `chain-curate --day` is idempotent, the second run writes no new parquet (Task 6 test `test_curate_day_is_idempotent`).

---

### Task 1: Quieter lot-size check

**Files:**
- Modify: `src/sigmacurve/data/quality.py:73-108` (`check_lot_sizes`)
- Test: `tests/data/test_quality.py`

**Interfaces:**
- Consumes: `lot_size_from_udiff(content) -> dict[tuple[str, date], int]`, `_lot_size_for(symbol, ts, history)`, `load_lot_sizes()`.
- Produces: `check_lot_sizes(store, start, end, *, symbol="NIFTY", lot_sizes=None) -> pd.DataFrame` (same signature) that flags a day only when **no** NIFTY expiry in the file carries the YAML lot for that day. The `detail` string keeps its format.

- [ ] **Step 1: Write the failing tests** in `tests/data/test_quality.py`, next to the existing lot-size tests, using the existing UDiFF fixture helper there:

```python
def test_transition_window_with_yaml_lot_present_is_not_flagged(store, udiff_with_lots) -> None:
    # 2026-01-05: YAML says 65; file has 75 on the Jan expiry and 65 on Feb and Mar.
    udiff_with_lots(date(2026, 1, 5), {date(2026, 1, 29): 75, date(2026, 2, 26): 65, date(2026, 3, 26): 65})
    rows = check_lot_sizes(store, date(2026, 1, 5), date(2026, 1, 5))
    assert rows.empty


def test_day_with_no_expiry_on_yaml_lot_is_flagged(store, udiff_with_lots) -> None:
    udiff_with_lots(date(2026, 1, 5), {date(2026, 1, 29): 75, date(2026, 2, 26): 75})
    rows = check_lot_sizes(store, date(2026, 1, 5), date(2026, 1, 5))
    assert len(rows) == 1 and "lot_sizes.yaml gives 65" in rows["detail"].iloc[0]
```

If `test_quality.py` has no fixture that writes a UDiFF raw file with chosen lots, add `udiff_with_lots(day, lots_by_expiry)` there, built from the UDiFF header in `tests/data/fixtures/BhavCopy_NSE_FO_0_0_0_20260703_F_0000.csv` with the `NewBrdLotQty` column set per expiry.

- [ ] **Step 2: Run** `pytest tests/data/test_quality.py -q -k lot` → the first new test FAILS (one row produced).
- [ ] **Step 3: Implement**: in the loop body, `if expected in lots.values(): continue` before building rows; keep one row per differing lot otherwise. Update the module docstring line for `lot_size_mismatch`.
- [ ] **Step 4: Run** `pytest -q` → all PASS; `ruff check src tests && ruff format --check src tests && mypy` → clean.
- [ ] **Step 5: Commit** `fix(data): lot-size check ignores transition windows`.

---

### Task 2: Schemas, settings and the secrets file

**Files:**
- Modify: `src/sigmacurve/data/schema.py`, `src/sigmacurve/data/settings.py`
- Create: `src/sigmacurve/data/secrets.py`
- Test: `tests/data/test_secrets.py`, `tests/data/test_store.py` (one new test)

**Interfaces:**
- Produces in `schema.py`:
  - `OPTION_CHAIN_COLUMNS = ("captured_at", "ts", "symbol", "expiry", "strike", "option_type", "last_price", "bid", "ask", "bid_qty", "ask_qty", "volume", "open_interest", "change_in_oi", "iv", "underlying", "depth_source", "source", "ingested_at", "data_version", "raw_file_id")`. `captured_at` tz-aware UTC; `ts` the trading date; `option_type` `"CE"|"PE"`; `iv` NSE's figure in percent or NaN; `depth_source` `"nse"|"kite"`.
  - `INTRADAY_BARS_COLUMNS = ("ts_start", "symbol", "instrument_type", "expiry", "strike", "open", "high", "low", "close", "volume", "open_interest", "interval", "source", "ingested_at", "data_version", "raw_file_id")`. `interval` is `"1m"`.
  - `KITE_INSTRUMENTS_COLUMNS = ("instrument_token", "tradingsymbol", "symbol", "instrument_type", "expiry", "strike", "lot_size", "tick_size", "as_of", "source", "ingested_at", "data_version", "raw_file_id")` and `"kite_instruments"` appended to `CURATED_TABLES`.
- Produces in `settings.py`: field `secrets_dir: Path` already exists; add `kite_redirect_port: int = 8765`, `capture_symbol: str = "NIFTY"`, `capture_expiry_days: int = 60`, `capture_strike_band: float = 0.10`, `capture_interval_minutes: int = 3`. `secrets_dir` gets the same absolute-path validator as `data_root`.
- Produces in `secrets.py`:
  - `@dataclass(frozen=True) class KiteCredentials: api_key: str; api_secret: str`
  - `@dataclass(frozen=True) class KiteToken: access_token: str; token_date: date; user_id: str`
  - `load_credentials(secrets_dir: Path) -> KiteCredentials` reads `kite.json` keys `api_key`, `api_secret`; raises `SecretsError` (new, subclass of `RuntimeError`) with a message naming the path and the missing key, never echoing values.
  - `load_token(secrets_dir: Path, today: date) -> KiteToken | None` reads `kite-token.json`; returns `None` when the file is absent or `token_date != today`.
  - `save_token(secrets_dir: Path, token: KiteToken) -> Path` writes `kite-token.json` atomically with mode `0o600` (best effort on Windows).

- [ ] **Step 1: Write failing tests** `tests/data/test_secrets.py`:

```python
def test_load_credentials_reads_both_keys(tmp_path): ...  # writes {"api_key": "k", "api_secret": "s"}, asserts dataclass fields
def test_missing_key_names_path_not_value(tmp_path): ...  # {"api_key": "k"} -> SecretsError, str(err) contains "api_secret" and str(path), not "k"
def test_save_then_load_token_roundtrip(tmp_path): ...
def test_stale_token_is_missing(tmp_path): ...  # token_date yesterday, load_token(today) is None
def test_absent_token_is_missing(tmp_path): ...
```

and in `tests/data/test_store.py`: `test_new_tables_are_queryable_when_empty` asserting `DataStore(tmp_path).query("select count(*) n from option_chain")["n"].iloc[0] == 0` and the same for `intraday_bars` and `kite_instruments` (check how `_create_view` handles an empty directory; make it return an empty frame with the schema's columns if it does not already).

- [ ] **Step 2: Run** `pytest tests/data/test_secrets.py tests/data/test_store.py -q` → FAIL (import errors).
- [ ] **Step 3: Implement** the three files as specified. Views for empty tables: `_create_view` creates `select * from (values ...) limit 0` with the schema's columns when no parquet exists.
- [ ] **Step 4: Run** full checks → PASS and clean.
- [ ] **Step 5: Commit** `feat(data): option_chain and intraday schemas, kite secrets file`.

---

### Task 3: NSE option-chain client and parser

**Files:**
- Create: `src/sigmacurve/data/nse_chain.py`, `tests/data/fixtures/nse_chain_NIFTY_sample.json` (captured live once by the implementer with the real endpoint, then trimmed to two expiries and ten strikes; no personal data in it)
- Test: `tests/data/test_nse_chain.py`

**Interfaces:**
- Consumes: `NSE_HEADERS`, `_request_with_retries`, `_new_client` from `nse_download.py`; `RawFile` from `store.py`.
- Produces:
  - `CHAIN_URL = "https://www.nseindia.com/api/option-chain-indices?symbol={symbol}"` and `CHAIN_URL_V3 = "https://www.nseindia.com/api/option-chain-v3?type=Indices&symbol={symbol}&expiry={expiry}"` (expiry `DD-Mon-YYYY`). The implementer checks live which one answers in December 2026 and sets `CHAIN_URL_DEFAULT` to it; the other stays as fallback on 404.
  - `class ChainUnavailable(Exception)` with `.status` and `.detail` (same shape as `_DayUnavailable`).
  - `new_chain_client() -> httpx.Client` performing the warm-up GET of `https://www.nseindia.com/` so cookies are set.
  - `fetch_chain(symbol: str, *, client: httpx.Client) -> bytes` → JSON bytes; raises `ChainUnavailable`; rejects a body that does not start with `{` or lacks `"records"` (`test_html_body_is_rejected`).
  - `parse_chain(content: bytes, raw: RawFile, *, captured_at: datetime) -> pd.DataFrame` with `OPTION_CHAIN_COLUMNS`; one row per (expiry, strike, option_type) present; `underlying` from `records.underlyingValue`; `ts` = `captured_at` in IST `.date()`; `depth_source = "nse"`, `source = "nse_chain"`.
  - `chain_filename(symbol: str, captured_at: datetime) -> str` = `f"{symbol}_{captured_at:%Y%m%d_%H%M%S}.json"` (IST).

- [ ] **Step 1: Write failing tests**:

```python
def test_parse_fixture_row_count_and_columns(fixture_bytes, raw): ...  # 2 expiries x 10 strikes x 2 types = 40 rows; columns == OPTION_CHAIN_COLUMNS
def test_parse_values_for_known_strike(fixture_bytes, raw): ...  # pick one CE row: last_price, open_interest, iv equal the fixture's numbers
def test_missing_side_gives_nan_not_row(raw): ...  # a strike with only PE gives one row
def test_captured_at_is_utc_and_ts_is_ist_date(raw): ...  # captured_at 2026-12-29T03:46Z -> ts 2026-12-29
def test_html_body_is_rejected(): ...  # MockTransport returning "<html>" -> ChainUnavailable
def test_fetch_warms_cookies_before_chain(): ...  # MockTransport records request order: "/" then "/api/option-chain..."
def test_chain_filename_uses_ist(): ...  # 2026-12-29T03:46:05Z -> "NIFTY_20261229_091605.json"
```

- [ ] **Step 2: Run** `pytest tests/data/test_nse_chain.py -q` → FAIL.
- [ ] **Step 3: Implement** `nse_chain.py`. JSON shape: `records.data[]` items carry `strikePrice`, `expiryDate` (`DD-Mon-YYYY`), optional `CE` and `PE` dicts with `lastPrice`, `bidprice`, `askPrice`, `bidQty`, `askQty`, `totalTradedVolume`, `openInterest`, `changeinOpenInterest`, `impliedVolatility`, `underlyingValue`. For v3 the same keys sit under `records.data` per expiry; the parser accepts both.
- [ ] **Step 4: Run** full checks → PASS and clean.
- [ ] **Step 5: Commit** `feat(data): NSE option-chain client and parser`.

---

### Task 4: Kite login command

**Files:**
- Create: `src/sigmacurve/data/kite.py` (login part), `src/sigmacurve/data/kite_login.py`
- Modify: `pyproject.toml` (add `kiteconnect>=5.0` to dependencies), `src/sigmacurve/data/__main__.py` (subcommand `kite-login`)
- Test: `tests/data/test_kite_login.py`

**Interfaces:**
- Consumes: `load_credentials`, `save_token`, `KiteToken`, `Settings`.
- Produces in `kite.py`:
  - `login_url(api_key: str) -> str` = `f"https://kite.zerodha.com/connect/login?v=3&api_key={api_key}"`.
  - `exchange_request_token(creds: KiteCredentials, request_token: str) -> KiteToken` wrapping `KiteConnect(api_key).generate_session(request_token, api_secret=...)`, taking `today` from `datetime.now(IST).date()`.
- Produces in `kite_login.py`:
  - `run_login(settings: Settings, *, exchange: Callable[[KiteCredentials, str], KiteToken] = exchange_request_token, open_browser: Callable[[str], object] = webbrowser.open, timeout_s: float = 300) -> Path`: starts `http.server` on `127.0.0.1:settings.kite_redirect_port`, prints the login URL, waits for one GET `/callback?request_token=...&status=success`, answers a plain "Token stored, you can close this tab", exchanges, saves and returns the token path. Any other path or `status != success` answers 400 and keeps waiting. Timeout raises `TimeoutError`.
  - CLI: `python -m sigmacurve.data kite-login` prints the URL and the stored path, never the token.

- [ ] **Step 1: Write failing tests**. `run_login` takes `port: int | None = None` (None means `settings.kite_redirect_port`; tests pass `0` for an ephemeral port) and `on_listening: Callable[[int], object] | None`, called with the bound port, so a test thread can `httpx.get` the callback URL:

```python
def test_callback_with_token_exchanges_and_saves(tmp_path): ...  # fake exchange returns KiteToken("tok", today, "YH"); file exists; json has no api_secret
def test_callback_without_success_status_is_rejected(tmp_path): ...  # handler answers 400, exchange not called
def test_printed_output_never_contains_token(tmp_path, capsys): ...
def test_timeout_raises(tmp_path): ...  # timeout_s=0.2, no request
```

- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**. `kiteconnect` is imported inside `exchange_request_token` only, so the test suite does not need the SDK's network pieces.
- [ ] **Step 4: Run** full checks → PASS and clean. `pip install -e ".[dev]"` once for the new dependency.
- [ ] **Step 5: Commit** `feat(data): kite-login command stores the daily access token`.

---

### Task 5: Kite instruments and minute candles

**Files:**
- Modify: `src/sigmacurve/data/kite.py`, `src/sigmacurve/data/__main__.py` (subcommands `kite-instruments`, `ingest-intraday`)
- Create: `src/sigmacurve/data/kite_history.py`, `tests/data/fixtures/kite_instruments_sample.csv` (20 NFO rows with the real column header, made-up tokens), `tests/data/fixtures/kite_candles_sample.json`
- Test: `tests/data/test_kite_history.py`

**Interfaces:**
- Consumes: `load_token`, `load_credentials`, `DataStore`, `trading_days`, `is_trading_day`.
- Produces in `kite.py`: `class KiteSession` with `__init__(self, creds: KiteCredentials, token: KiteToken)`, `instruments_csv(self, exchange: str = "NFO") -> bytes` (GET `https://api.kite.trade/instruments/NFO` with header `Authorization: token {api_key}:{access_token}`, `X-Kite-Version: 3`, via httpx so tests can mock), `candles(self, instrument_token: int, start: datetime, end: datetime, *, interval: str = "minute", oi: bool = True) -> bytes` (GET `https://api.kite.trade/instruments/historical/{token}/{interval}?from=...&to=...&oi=1`, times IST `YYYY-MM-DD HH:MM:SS`). Both go through a `_throttle()` that enforces at most 3 calls per second.
- Produces in `kite_history.py`:
  - `parse_instruments(content: bytes, raw: RawFile, *, as_of: date, symbol: str = "NIFTY") -> pd.DataFrame` with `KITE_INSTRUMENTS_COLUMNS`, keeping rows whose `name == symbol` and `segment == "NFO-OPT"|"NFO-FUT"` plus the index row from NSE segment (`tradingsymbol == "NIFTY 50"`), `instrument_type` mapped to `IDX|FUT|CE|PE`.
  - `parse_candles(content: bytes, raw: RawFile, *, symbol, instrument_type, expiry, strike) -> pd.DataFrame` with `INTRADAY_BARS_COLUMNS`; `ts_start` tz-aware IST converted to UTC; `interval="1m"`, `source="kite"`.
  - `candle_windows(start: date, end: date) -> list[tuple[datetime, datetime]]` splitting into at most 60-day windows aligned to IST 09:15 and 15:30.
  - `ingest_intraday(store, session, *, symbol, start, end, kinds=("IDX","FUT")) -> list[IngestResult]`: for each instrument of the kinds listed between start and end (futures: the near-month contract per day from `instruments`), fetch per window, write raw `raw/kite/{yyyy}/{mm}/{token}_{start:%Y%m%d}_{end:%Y%m%d}.json`, curate. Options are out of scope for history (expired contracts are not served by Kite).

- [ ] **Step 1: Write failing tests**: `test_parse_instruments_keeps_only_symbol_rows`, `test_instrument_types_map`, `test_parse_candles_times_are_utc` (first candle `2025-06-02 09:15 IST` → `03:45Z`), `test_candle_windows_split_at_60_days` (2025-01-01..2025-04-30 → 2 windows), `test_throttle_spaces_calls` (four calls take ≥ 1 s with a fake clock), `test_ingest_intraday_writes_raw_then_curated(tmp_path)` with a `MockTransport`, `test_authorization_header_shape`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(data): kite instrument dump and minute candles`.

---

### Task 6: Capture tick and end-of-day curation

**Files:**
- Create: `src/sigmacurve/data/chain_capture.py`
- Modify: `src/sigmacurve/data/__main__.py` (subcommands `capture-tick`, `chain-curate --day`), `src/sigmacurve/data/quality.py` (new checks `capture_gap`, `kite_missing`; add both to `REPORT_CHECKS` only if `write_quality_report` should own them — it should not: they are written at capture time, so leave `REPORT_CHECKS` unchanged)
- Test: `tests/data/test_chain_capture.py`

**Interfaces:**
- Consumes: `fetch_chain`, `parse_chain`, `chain_filename`, `new_chain_client`, `load_token`, `is_trading_day`, `DataStore`, `Settings`.
- Produces:
  - `@dataclass(frozen=True) class CaptureResult: captured_at: datetime; status: Literal["captured", "outside_hours", "not_trading_day", "gap"]; rows: int; raw_file_id: str | None; detail: str`
  - `in_market_hours(now_ist: datetime) -> bool` (09:15 ≤ t ≤ 15:30 inclusive).
  - `scope(chain: pd.DataFrame, *, today: date, expiry_days: int, strike_band: float) -> pd.DataFrame` keeps `today <= expiry <= today + expiry_days` and `abs(strike/underlying - 1) <= strike_band`.
  - `run_tick(store: DataStore, settings: Settings, *, now: datetime | None = None, client: httpx.Client | None = None, depth: Callable[[pd.DataFrame], pd.DataFrame] | None = None) -> CaptureResult`: gate → fetch → write raw under `source="nse_chain"` (filename from `chain_filename`; if the same name exists with different bytes, append `_1`, `_2`) → parse → scope → optional `depth` enrichment (Task 7) → write one curated parquet per tick to `option_chain` with `part_id=raw_file_id` (lands under `curated/option_chain/yyyy/mm/`). On `ChainUnavailable`: one warm client retry, then a `data_quality` row `check="capture_gap"`, `detail=f"{captured_at.isoformat()}: {err.detail}"` and `status="gap"`. Prints one line like `ingest_range` does.
  - `curate_day(store, settings, *, day: date) -> int`: scans `raw/nse_chain/yyyy/mm/{symbol}_{day:%Y%m%d}_*.json`, curates any tick whose `raw_file_id` has no curated part yet (`store.has_curated`), returns the number of ticks curated. This is the repair path when the tick-time write failed; normal ticks are already curated.
  - `kite_missing_row(day: date, now: datetime) -> pd.DataFrame` written once per trading day by the first tick that finds `load_token(...) is None`.

- [ ] **Step 1: Write failing tests** (MockTransport serving the Task 3 fixture; `now` injected):

```python
def test_tick_outside_hours_does_nothing(tmp_path): ...  # 08:59 IST -> outside_hours, no files
def test_tick_on_holiday_does_nothing(tmp_path): ...
def test_tick_writes_raw_and_curated_rows(tmp_path): ...  # raw file exists; option_chain count == scoped rows
def test_scope_keeps_today_expiry(): ...
def test_scope_drops_far_strikes(): ...  # underlying 24000, band 0.10 -> 21600..26400 kept
def test_tick_failure_logs_gap_and_returns(tmp_path): ...  # transport raises -> status gap, data_quality has capture_gap
def test_two_ticks_same_minute_do_not_collide(tmp_path): ...  # same now, different bytes -> two raw files
def test_curate_day_is_idempotent(tmp_path): ...  # run twice -> second returns 0, parquet count unchanged
def test_first_tick_without_token_writes_kite_missing_once(tmp_path): ...
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(data): chain capture tick and end-of-day curation`.

---

### Task 7: Kite websocket depth enrichment

**Files:**
- Create: `src/sigmacurve/data/kite_ticker.py`
- Modify: `src/sigmacurve/data/chain_capture.py` (wire `depth=` when a token exists), `src/sigmacurve/data/__main__.py` (`capture-tick` gains `--no-kite`)
- Test: `tests/data/test_kite_ticker.py`

**Interfaces:**
- Consumes: `KiteSession`, `load_token`, `kite_instruments` table (Task 5), `OPTION_CHAIN_COLUMNS`.
- Produces:
  - `token_map(store, *, symbol, expiries: list[date], strikes: list[float]) -> dict[tuple[date, float, str], int]` from the latest `kite_instruments` rows.
  - `snapshot_depth(creds, token, instrument_tokens: list[int], *, wait_s: float = 5.0, ticker_factory=...) -> dict[int, DepthTick]` where `DepthTick(bid, ask, bid_qty, ask_qty, last_price, open_interest, volume)`: opens `KiteTicker`, subscribes in `MODE_FULL`, collects the first tick per token for up to `wait_s`, closes. Tokens beyond 3000 are truncated with a logged warning.
  - `merge_depth(chain: pd.DataFrame, depth: dict[int, DepthTick], tokens: dict[tuple[date, float, str], int]) -> pd.DataFrame`: rows with a tick get Kite bid/ask/qty and `depth_source="kite"`; others unchanged.
- The ticker is only ever opened when `load_token` is not `None`; it is never opened in tests (factory injected).

- [ ] **Step 1: Write failing tests**: `test_merge_depth_overwrites_only_matched_rows`, `test_merge_depth_sets_depth_source`, `test_snapshot_depth_times_out_with_partial(fake_ticker)`, `test_token_map_from_instruments_table(tmp_path)`, `test_more_than_3000_tokens_are_truncated(caplog)`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(data): kite websocket depth on captured strikes`.

---

### Task 8: Deploy folder for the Mumbai VM

**Files:**
- Create: `deploy/README.md`, `deploy/vm.env.example`, `deploy/create-vm.sh`, `deploy/install.sh`, `deploy/sigmacurve.cron`, `deploy/tick.sh`, `deploy/push-token.sh`, `deploy/pull-data.sh`
- Modify: `.gitignore` (add `deploy/vm.env`)
- Test: `tests/deploy/test_cron_schedule.py`

**Interfaces / contents:**
- `vm.env.example`: `GCP_PROJECT=your-project-id`, `GCP_ZONE=asia-south1-a`, `VM_NAME=sigmacurve-capture`, `MACHINE_TYPE=e2-small`, `DISK_GB=50`, `REPO_URL=https://github.com/nakulsai95/sigmacurve.git`.
- `create-vm.sh`: `set -euo pipefail`, sources `vm.env`, runs `gcloud compute instances create "$VM_NAME" --project "$GCP_PROJECT" --zone "$GCP_ZONE" --machine-type "$MACHINE_TYPE" --image-family=debian-12 --image-project=debian-cloud --boot-disk-size="${DISK_GB}GB" --boot-disk-type=pd-balanced --tags=sigmacurve-capture`. Keeps the ephemeral external IP for outbound NSE and Kite traffic, and adds a firewall rule for the tag that denies all ingress except IAP SSH (`35.235.240.0/20`, tcp:22). Idempotent: skips if the instance or rule exists.
- `install.sh` (run on the VM via `gcloud compute ssh --tunnel-through-iap`): `timedatectl set-timezone Asia/Kolkata`, `apt-get install -y python3.11-venv git`, clone or pull the repo into `/srv/sigmacurve`, `python3 -m venv /srv/venv && /srv/venv/bin/pip install -e /srv/sigmacurve`, `mkdir -p /srv/sigmacurve-data /srv/sigmacurve-secrets && chmod 700 /srv/sigmacurve-secrets`, install `sigmacurve.cron` into `/etc/cron.d/sigmacurve`, write `/etc/sigmacurve.env` with `SIGMACURVE_DATA_ROOT=/srv/sigmacurve-data` and `SIGMACURVE_SECRETS_DIR=/srv/sigmacurve-secrets`.
- `sigmacurve.cron` (IST because the VM timezone is set):
  ```
  15-59/3 9  * * 1-5 root /srv/sigmacurve/deploy/tick.sh
  */3     10-14 * * 1-5 root /srv/sigmacurve/deploy/tick.sh
  0-30/3  15 * * 1-5 root /srv/sigmacurve/deploy/tick.sh
  45      15 * * 1-5 root /srv/sigmacurve/deploy/tick.sh curate
  0       8  * * 1-5 root /srv/sigmacurve/deploy/tick.sh daily
  ```
  `tick.sh` sources `/etc/sigmacurve.env`, `flock -n /run/sigmacurve-tick.lock`, and runs `capture-tick`, or `chain-curate --day today`, or (for `daily`) `ingest --from yesterday --to yesterday && kite-instruments` so the daily bhavcopy and the Kite instrument dump land every morning. Logs append to `/srv/sigmacurve-data/logs/YYYY-MM.log`.
- `push-token.sh` (laptop): `gcloud compute scp "$SIGMACURVE_SECRETS_DIR/kite-token.json" "$VM_NAME:/srv/sigmacurve-secrets/" --tunnel-through-iap` then `chmod 600` over ssh. `kite-login` prints the exact command to run next.
- `pull-data.sh` (laptop): `gcloud compute scp --recurse` of `curated/option_chain` and `curated/intraday_bars` into the local data root, skipping files that exist (rsync over IAP if available).
- `tests/deploy/test_cron_schedule.py`: parse `sigmacurve.cron` and assert the set of fire times on a weekday equals `{09:15, 09:18, ..., 15:30}` every 3 minutes (126 ticks) plus 15:45 and 08:00. Use a small cron-field expander in the test, no new dependency.

- [ ] **Step 1: Write the failing test**, **Step 2: Run** → FAIL (file missing). **Step 3: Write the files.** `shellcheck` is not in CI; keep scripts POSIX-plain with `set -euo pipefail`.
- [ ] **Step 4: Run** full checks → PASS.
- [ ] **Step 5: Commit** `feat(deploy): Mumbai e2-small capture host scripts`.

---

### Task 9: First live day and decision record

**Files:**
- Create: `docs/decisions/0005-capture-host-and-feeds.md`
- Modify: `README.md` ("Where things live": secrets dir, VM, the morning routine), `docs/slack-setup.md` is untouched.

**Steps (this task runs on Nakul's accounts, with Nakul):**

- [ ] **Step 1:** Nakul fills `deploy/vm.env` from `vm.env.example` and runs `deploy/create-vm.sh` then `install.sh` from the laptop, in a terminal he drives. Claude reads outputs only.
- [ ] **Step 2:** On the laptop, Nakul creates `D:\sigmacurve-secrets\kite.json` (already requested) and runs `python -m sigmacurve.data kite-login`, signs in, then runs the printed `push-token.sh` line.
- [ ] **Step 3:** On the next trading day at 09:20 IST: `gcloud compute ssh ... -- tail -20 /srv/sigmacurve-data/logs/$(date +%Y-%m).log` shows `captured` lines with `rows=` around 400 and `depth_source=kite` counts in the detail. If `gap` lines dominate, stop and debug on the VM with `capture-tick` run by hand; do not edit cron timings blind.
- [ ] **Step 4:** After 15:45 IST: `pull-data.sh`, then locally `DataStore(...).query("select count(*), min(captured_at), max(captured_at) from option_chain")` shows about 126 ticks. Paste the three numbers into the Notion Open Questions page as the plan-2 acceptance note and in `#experiments`.
- [ ] **Step 5:** Write decision 0005: host e2-small `asia-south1-a` (why Mumbai, why not the free US micro), NSE chain feed primary and Kite depth secondary, manual morning login with laptop-to-VM token copy, no inbound ports. Update README. Commit `docs: decision 0005 and capture runbook`.

Plan 2 is done when a full trading day's chain is on the VM and pulled locally with zero `capture_gap` rows, or every gap row has an explanation in Notion.

---

## Plans 3 to 5 (unchanged scope, order confirmed 2026-12-26)

| Plan | Scope | Depends on |
|---|---|---|
| 3. Features and labels | Trend, momentum, volatility, absorption, structure features; Black-Scholes IV with `calc_version`; `iv_disagreement` and `stale_quote` quality checks; `config/labels.yaml`; rule labeller; baselines; `feature_snapshots`, `state_labels`; `recompute` command | Plan 1 (daily), Plan 2 (absorption, IV) |
| 4. API contract | Pydantic models, stub FastAPI on fixtures, `api/openapi.json`, then routers on the real store | Plan 3 signatures |
| 5. Console | React + TypeScript + Vite, Timeline, Explain, Option chain, Data quality screens | Plan 4 |

Nakul asked on 2026-12-26 for something to open as early as possible: once plan 2's VM is capturing, plan 3's daily features and a minimal Timeline screen (plans 4 and 5 trimmed to the one endpoint and one screen) come before the remaining capture polish.
