# Plan 3: Features, State Labels and the First Console Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Open a browser on a NIFTY chart from 2015 to today with the four operational states (bullish, bearish, range-bound, transitioning) drawn under the price, computed only from past data, and click any day to see which rule fired, the feature values it compared, and the NSE files those values came from.

**Architecture:** `features/` gains trend, momentum, volatility and structure functions, each a pure NumPy function with explicit lookbacks and NaN where the lookback is incomplete. A registry maps feature names such as `er_20` to those functions with a `calc_version`; `recompute` writes `feature_snapshots` for the full history. `state/` holds a rule labeller driven by `config/labels.yaml`, writing `state_labels` with the rule id per day. `api/` is a read-only FastAPI over the store with an exported `openapi.json`. `web/` is a Vite React TypeScript app with two screens, Timeline and Explain, using a client generated from that schema.

**Tech Stack:** Python 3.11, NumPy, pandas, DuckDB, FastAPI, uvicorn, pydantic v2; Node 24, Vite, React 18, TypeScript, lightweight-charts, openapi-typescript; Vitest for the web tests.

**Spec:** `docs/superpowers/specs/2026-11-23-year1-research-platform-design.md`, sections "Features and labels", "Backend", "Console", plus the research doc `docs/research/foundational-hypothesis-v1.0.txt` sections 5, 6 and the week-1 learning logs. Option chain and Data quality screens, ATM IV, term structure and absorption features wait for plan 2's data and are **not** in this plan.

## Global Constraints

- No look-ahead: every feature value at index `i` uses inputs `[.., i]` only; every label at day `d` uses features at `d` and earlier only. Each feature module gets a shift test: appending a new price must not change any earlier output.
- Features take explicit lookbacks and return `NDArray[np.float64]` aligned to the input, NaN for the first `window - 1` entries. No defaults for lookbacks inside the functions; defaults live in the registry.
- `features/` imports nothing from `state/` or `api/`; `state/` imports `features/` only; `api/` imports both plus `data/`. Import direction from decision 0002 is enforced by `tests/test_imports.py`.
- Thresholds live in `config/labels.yaml`, never as constants in code. The file carries the Notion Open Question id next to every threshold.
- New tables: `feature_snapshots` and `state_labels`, both already in `CURATED_TABLES`; schemas below. Every row carries `REQUIRED_COLUMNS` plus `calc_version` (features) or `rule_version` (labels). `raw_file_id` on these rows is the SHA-256 of the sorted list of daily-bar `raw_file_id`s in the lookback, so Explain can list the source files.
- API is read-only: only GET routes; no route writes to the store. `openapi.json` is committed and a test fails when the live schema differs from the committed file.
- The console runs against `http://127.0.0.1:8000` by default; it never contains data, secrets or hard-coded dates. It is a research instrument, not a trading recommendation: the only copy about states uses the research doc's words ("evidence of", "working definition").
- Lint and typing as before. Web: `npm run lint` (eslint with the Vite template rules), `npm run typecheck` (`tsc --noEmit`), `npm test` (Vitest). CI gets a second job for `web/`.
- Every new feature gets a row in the Notion Feature Definitions database (name, formula, lookback, calc_version, module) in Task 10; the code does not call Notion.

## Review Focus

1. Flat price windows: `regression_slope` on constant prices gives slope 0 with `se` 0, and the labeller must not divide by zero when computing `t = slope / se`; treat `se == 0` as "not significant" (Task 1 test `test_constant_prices_give_zero_slope_and_se`, Task 5 test `test_zero_se_is_not_significant`).
2. Gaps in the trading calendar: features are computed over bars, not calendar days, so a 4-day weekend is one step; the Timeline shows the gap as adjacent bars (Task 4 test `test_recompute_uses_bar_index_not_calendar`).
3. A feature with an incomplete lookback at the very start of history: labels must be `None`, not "range-bound" by default (Task 5 test `test_incomplete_features_give_no_label`).
4. Request for a range with no data (before 2015 or a future date): the API returns an empty series with `200`, not `500` (Task 7 test `test_empty_range_is_200_with_empty_arrays`).
5. Explain for a day that is not a trading day: `404` with a message naming the nearest prior trading day (Task 7 test `test_explain_non_trading_day_404_names_prior_day`).

---

### Task 1: Trend features

**Files:**
- Create: `src/sigmacurve/features/trend.py`
- Test: `tests/features/test_trend.py` (move the two existing test files into `tests/features/` with an `__init__.py` in the same commit)

**Interfaces:**
- Consumes: `_validate_prices` pattern from `returns.py` (copy the same validation, do not import a private name).
- Produces, all `(prices: ArrayLike, window: int) -> NDArray[np.float64]` unless stated:
  - `ema(prices, window)`: standard EMA with `alpha = 2 / (window + 1)`, seeded with the simple mean of the first `window` prices, NaN before that.
  - `regression_slope(prices, window) -> tuple[NDArray, NDArray]`: ordinary least squares of `log(price)` on `0..window-1`, returns `(slope, se)` per bar where `se` is the standard error of the slope. Both NaN before `window - 1`.
  - `price_to_ma(prices, window)`: `price / sma(window) - 1`.
  - `swing_structure(highs, lows, window) -> NDArray[np.float64]`: `+1` when the window's last high is above the previous window's high and last low above previous low (higher-high and higher-low), `-1` for the mirror, `0` otherwise; NaN before `2 * window - 1`.

- [ ] **Step 1: Write failing tests**:

```python
def test_ema_matches_pandas_ewm_after_seed(): ...  # compare against pandas ewm(span=window, adjust=False) on a seeded series, atol 1e-9
def test_regression_slope_on_exact_exponential_growth(): ...  # prices = exp(0.01 * t) -> slope 0.01 everywhere after seed, se ~ 0
def test_constant_prices_give_zero_slope_and_se(): ...
def test_price_to_ma_zero_when_flat(): ...
def test_swing_structure_path_a_is_plus_one(): ...  # learning-log path A with highs=lows=prices, window 2
def test_trend_features_have_no_look_ahead(): ...  # appending a price leaves earlier outputs bit-identical, for all four
def test_nan_prefix_lengths(): ...
```

- [ ] **Step 2: Run** `pytest tests/features/test_trend.py -q` → FAIL.
- [ ] **Step 3: Implement** `trend.py`. Use a rolling OLS with precomputed sums for speed (history is about 2,900 bars, a Python loop is acceptable, as in `rolling_efficiency_ratio`).
- [ ] **Step 4: Run** full checks → PASS and clean.
- [ ] **Step 5: Commit** `feat(features): trend features (ema, regression slope, price to MA, swing structure)`.

---

### Task 2: Momentum and volatility features

**Files:**
- Create: `src/sigmacurve/features/momentum.py`, `src/sigmacurve/features/volatility.py`
- Test: `tests/features/test_momentum.py`, `tests/features/test_volatility.py`

**Interfaces:**
- `momentum.rate_of_change(prices, window)`: `price[i] / price[i - window] - 1`, NaN for the first `window`.
- `momentum.return_zscore(prices, window)`: z-score of today's log return against the mean and standard deviation (ddof 1) of the previous `window` log returns (today excluded from the reference, per research doc 5.1). NaN until `window + 1` prices exist.
- `volatility.realised_volatility(prices, window, *, periods_per_year: int = 252)`: annualised standard deviation of log returns over the trailing `window` returns.
- `volatility.volatility_ratio(prices, short_window, long_window)`: `realised_volatility(short) / realised_volatility(long)`; the expansion/contraction measure from research doc 4.4.

- [ ] **Step 1: Write failing tests**: `test_roc_path_a_window_5_is_500_over_24000`, `test_zscore_reference_excludes_today` (construct a series where including today changes the sign), `test_realised_vol_of_constant_returns_is_zero`, `test_realised_vol_annualisation` (daily std 0.01 → 0.01 * sqrt(252)), `test_vol_ratio_above_one_when_recent_vol_higher`, `test_no_look_ahead` for each module.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(features): momentum and realised volatility`.

---

### Task 3: Structure features

**Files:**
- Create: `src/sigmacurve/features/structure.py`
- Test: `tests/features/test_structure.py`

**Interfaces:**
- `trailing_range(highs, lows, window) -> tuple[NDArray, NDArray]`: `(range_high, range_low)` over the **previous** `window` bars, excluding today, so today's close can be compared against it. NaN for the first `window`.
- `acceptance(closes, range_high, range_low, bars: int) -> NDArray[np.float64]`: `+1` when the last `bars` closes are all above `range_high` of their own day, `-1` when all below `range_low`, `0` otherwise (the research doc 7.3 "remains beyond the level" test). NaN where any input is NaN.
- `distance_to_extremes(closes, highs, lows, window) -> tuple[NDArray, NDArray]`: `(close / trailing_high - 1, close / trailing_low - 1)` with the trailing window including today.

- [ ] **Step 1: Write failing tests**: `test_trailing_range_excludes_today`, `test_acceptance_needs_all_bars_above` (2 of 3 above → 0), `test_acceptance_negative_side`, `test_distance_to_extremes_zero_at_new_high`, `test_no_look_ahead`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(features): trailing range, acceptance and distance to extremes`.

---

### Task 4: Feature registry, `feature_snapshots` and `recompute`

**Files:**
- Create: `src/sigmacurve/features/registry.py`, `src/sigmacurve/features/compute.py`, `src/sigmacurve/features/__main__.py`
- Modify: `src/sigmacurve/data/schema.py` (add `FEATURE_SNAPSHOTS_COLUMNS`), `src/sigmacurve/data/store.py` only if `write_curated` needs a `part_id` for non-raw-derived tables (it already accepts `part_id`)
- Test: `tests/features/test_registry.py`, `tests/features/test_compute.py`

**Interfaces:**
- `FEATURE_SNAPSHOTS_COLUMNS = ("ts", "symbol", "name", "value", "lookback", "calc_version", "input_raw_file_ids", "source", "ingested_at", "data_version", "raw_file_id")`. One row per (ts, symbol, name). `input_raw_file_ids` is a sorted, comma-joined list of the daily-bar raw ids in the lookback; `raw_file_id` is its SHA-256.
- `registry.py`:
  - `@dataclass(frozen=True) class FeatureSpec: name: str; module: str; function: str; lookback: int; calc_version: str; inputs: tuple[str, ...]; output: int | None = None; kwargs: Mapping[str, int] = field(default_factory=dict)` where `inputs` is a subset of `("close", "high", "low", "range_high_20", "range_low_20")` (the last two let `accept_3` consume another feature's output, computed first), `output` selects an element when the function returns a tuple (`slope_20` is output 0 and `slope_se_20` output 1 of `regression_slope`), and `kwargs` carries extra arguments such as `bars=3` or `short_window=5, long_window=20`.
  - `FEATURES: dict[str, FeatureSpec]` with exactly these names and lookbacks: `er_20` (rolling_efficiency_ratio, 20), `ema_20`, `ema_50`, `ema_200`, `slope_20` and `slope_se_20` (from `regression_slope`, 20), `pma_50` (price_to_ma, 50), `swing_10` (swing_structure, 10), `roc_10`, `zret_20`, `rv_20`, `rv_ratio_5_20`, `range_high_20`, `range_low_20`, `accept_3` (acceptance over `range_*_20`, 3 bars), `dist_high_20`, `dist_low_20`. All `calc_version = "1.0"`.
  - `feature_names() -> list[str]`, `spec(name) -> FeatureSpec` (KeyError with the list of valid names).
- `compute.py`:
  - `load_closes(store, symbol, start, end, *, warmup_bars: int) -> pd.DataFrame` returns daily `IDX` bars (`ts, open, high, low, close, raw_file_id`) from `daily_bars` starting `warmup_bars` bars **before** `start`, so features at `start` are complete.
  - `compute_features(bars: pd.DataFrame, names: Sequence[str]) -> pd.DataFrame` → long frame `FEATURE_SNAPSHOTS_COLUMNS` for the requested names, restricted to `ts >= start` by the caller.
  - `recompute(store, symbol, start, end, *, names=None) -> int`: computes and writes `feature_snapshots` partitioned by `ts`, one parquet per (month, calc batch) with `part_id = sha256(f"{symbol}{start}{end}{','.join(names)}{calc_version}")[:12]`; replaces earlier parts for the same months and names (delete then write, the way `write_quality_report` replaces its own checks). Returns rows written.
- CLI: `python -m sigmacurve.features recompute --symbol NIFTY --from 2015-01-01 --to 2026-12-31 [--names ...]`.

- [ ] **Step 1: Write failing tests**: `test_registry_names_are_unique_and_match_functions` (every spec resolves by `importlib` to a callable), `test_compute_er_20_matches_direct_call` (synthetic bars), `test_input_raw_file_ids_span_lookback_only` (20-bar lookback lists exactly 20 ids), `test_recompute_uses_bar_index_not_calendar` (bars with a 4-day gap: `er_20` at the day after the gap equals ER over the 20 previous **bars**), `test_recompute_is_replace_not_append(tmp_path)` (run twice → row count unchanged), `test_recompute_restricts_output_to_requested_range_after_warmup`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Run on real data**: `SIGMACURVE_DATA_ROOT=D:/sigmacurve-data python -m sigmacurve.features recompute --symbol NIFTY --from 2015-01-01 --to 2026-12-31` → prints rows written; a DuckDB count per name equals the number of trading days with complete lookback. Commit nothing from this step.
- [ ] **Step 6: Commit** `feat(features): registry, feature_snapshots and recompute`.

---

### Task 5: Rule labeller and `state_labels`

**Files:**
- Create: `config/labels.yaml`, `src/sigmacurve/state/rules.py`, `src/sigmacurve/state/labeller.py`, `src/sigmacurve/state/__main__.py`
- Modify: `src/sigmacurve/data/schema.py` (add `STATE_LABELS_COLUMNS`)
- Test: `tests/state/test_rules.py`, `tests/state/test_labeller.py`, `tests/test_imports.py`

**Interfaces:**
- `STATE_LABELS_COLUMNS = ("ts", "symbol", "state", "rule_id", "rule_version", "evidence", "input_raw_file_ids", "source", "ingested_at", "data_version", "raw_file_id")`. `state` in `("bullish", "bearish", "range_bound", "transitioning")`; `evidence` is a JSON string of `{feature_name: value}` for the features the rule compared.
- `config/labels.yaml` (initial values, each line tagged with its Notion open question; the numbers are the builder's starting point and are expected to move after Mohan's review):
  ```yaml
  rule_version: "1.0"
  thresholds:
    er_trend_min: 0.30        # SC-Q-11 efficiency needed to call a trend
    slope_t_min: 2.0          # SC-Q-12 slope / se needed for direction
    range_bars: 20            # SC-Q-13 trailing range window
    acceptance_bars: 3        # SC-Q-13 closes outside the range to accept a break
    transition_bars: 5        # SC-Q-15 bars after a state change that stay "transitioning"
  rules:                      # evaluated in order; first match wins
    - id: R1_bull_trend
      state: bullish
      when: "er_20 >= er_trend_min and slope_t >= slope_t_min"
    - id: R2_bear_trend
      state: bearish
      when: "er_20 >= er_trend_min and slope_t <= -slope_t_min"
    - id: R3_break_up
      state: transitioning
      when: "accept_3 == 1 and er_20 < er_trend_min"
    - id: R4_break_down
      state: transitioning
      when: "accept_3 == -1 and er_20 < er_trend_min"
    - id: R5_range
      state: range_bound
      when: "er_20 < er_trend_min and accept_3 == 0"
    - id: R6_other
      state: transitioning
      when: "true"
  ```
  `slope_t` is a derived input `slope_20 / slope_se_20`, defined as `0.0` when `slope_se_20 == 0`. After any rule assigns a state different from the previous day's final state, the next `transition_bars - 1` days are overridden to `transitioning` with `rule_id = "T_persist"` unless a trend rule (R1 or R2) fires with the same direction as the new state. This is the only stateful step and it only looks backward.
- `rules.py`: `load_rules(path: Path | None = None) -> RuleSet` (`RuleSet(rule_version, thresholds: dict[str, float], rules: list[Rule(id, state, when)])`); `evaluate(ruleset, features: Mapping[str, float]) -> tuple[Rule, dict[str, float]]` with a tiny safe evaluator over `and`, `or`, comparisons, `==`, unary minus, names and numbers (an `ast` walk that whitelists node types; no `eval`). Missing or NaN feature → the rule does not match; if no rule matches → the last rule (`when: "true"`). Returns the rule and the evidence dict of the names it referenced.
- `labeller.py`: `label_range(store, symbol, start, end, *, ruleset=None) -> pd.DataFrame` reading `feature_snapshots`, pivoting to wide, applying `evaluate` per day then the transition override; `write_labels(store, frame) -> int` replacing the months it covers. `label_at(store, symbol, ts) -> LabelExplain | None` with `LabelExplain(ts, state, rule_id, rule_version, evidence, thresholds, input_raw_file_ids, state_run_start: date)` where `state_run_start` is the first day of the current unbroken run of that state.
- CLI: `python -m sigmacurve.state label --symbol NIFTY --from --to`.
- `tests/test_imports.py`: parse every module under `src/sigmacurve/features` with `ast` and assert no import of `sigmacurve.state` or `sigmacurve.api`; same for `state` not importing `api`.

- [ ] **Step 1: Write failing tests**:

```python
def test_evaluator_rejects_calls_and_attributes(): ...  # "__import__('os')" -> ValueError at load
def test_path_a_features_label_bullish(): ...  # er_20=1.0, slope_t=5 -> R1_bull_trend
def test_zero_se_is_not_significant(): ...  # slope_se_20=0 -> slope_t 0 -> never R1/R2
def test_incomplete_features_give_no_label(): ...  # NaN er_20 -> state None, no row
def test_first_match_wins_order(): ...
def test_transition_override_after_state_change(): ...  # bull,bull,range... -> days 3..6 transitioning T_persist
def test_trend_rule_ends_transition_early(): ...
def test_label_at_reports_run_start(tmp_path): ...
def test_labels_depend_only_on_past(tmp_path): ...  # labelling [start, d] then [start, d+30]: rows for <= d identical
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Run on real data**: `python -m sigmacurve.state label --symbol NIFTY --from 2015-01-01 --to 2026-12-31`; print the state distribution (`select state, count(*) from state_labels group by 1`). Sanity: no state has more than 70 percent of days, and 2020-03 is not labelled range_bound. If either fails, record it as a finding for Mohan, do not tune thresholds silently.
- [ ] **Step 6: Commit** `feat(state): rule labeller, labels.yaml and state_labels`.

---

### Task 6: Baselines and a label report

**Files:**
- Create: `src/sigmacurve/state/baselines.py`, `src/sigmacurve/state/report.py`
- Test: `tests/state/test_baselines.py`

**Interfaces:**
- `majority_baseline(states: Sequence[str], *, train_until_index: int) -> list[str]`: predicts the most frequent state seen up to `train_until_index` for every later day.
- `persistence_baseline(states: Sequence[str]) -> list[str | None]`: predicts yesterday's state.
- `transition_matrix(states: Sequence[str]) -> pd.DataFrame`: 4 x 4 empirical next-day transition frequencies (research doc 6.4), rows sum to 1.
- `run_lengths(states) -> pd.DataFrame`: per state, count, mean and median run length in bars.
- `report.py`: `label_report(store, symbol, start, end) -> dict[str, object]` with the distribution, transition matrix, run lengths, and persistence-baseline agreement; CLI `python -m sigmacurve.state report ...` prints it as Markdown. This is the first table Mohan reviews.

- [ ] **Step 1: Write failing tests**: `test_majority_uses_only_training_prefix`, `test_persistence_shifts_by_one`, `test_transition_rows_sum_to_one`, `test_run_lengths_on_known_sequence`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS.**
- [ ] **Step 5: Commit** `feat(state): baselines, transition matrix and label report`.

---

### Task 7: Read-only API with committed OpenAPI schema

**Files:**
- Create: `src/sigmacurve/api/app.py`, `src/sigmacurve/api/models.py`, `src/sigmacurve/api/deps.py`, `src/sigmacurve/api/routers/{bars,features,labels,quality}.py`, `api/openapi.json`, `src/sigmacurve/api/__main__.py`
- Modify: `pyproject.toml` (`fastapi>=0.115`, `uvicorn[standard]>=0.30`, dev `httpx` already present)
- Test: `tests/api/test_bars.py`, `tests/api/test_features.py`, `tests/api/test_labels.py`, `tests/api/test_openapi.py`

**Interfaces (routes, all GET, all take `symbol: str = "NIFTY"`):**
- `/health` → `{"status": "ok", "data_root": "<path>", "tables": {table: row_count}}`.
- `/bars?from&to` → `BarsResponse(symbol, ts: list[date], open, high, low, close: list[float], source_files: list[str])` from `daily_bars` IDX rows.
- `/features?from&to&names=er_20,ema_50` → `FeaturesResponse(symbol, ts: list[date], series: dict[str, FeatureSeries(values: list[float | None], lookback: int, calc_version: str)])`. Unknown name → `422` listing valid names. Reads `feature_snapshots`; if a name has no snapshot rows in the range it computes on request from bars (small ranges only: `to - from <= 400` days, else `409` asking for `recompute`).
- `/features/names` → `list[FeatureSpecOut(name, module, lookback, calc_version)]`.
- `/labels?from&to` → `LabelsResponse(symbol, rule_version, runs: list[StateRun(state, start: date, end: date, rule_id_at_start)])`. Runs, not per-day rows, so the band draws cheaply.
- `/labels/explain?ts=` → `ExplainResponse(ts, state, rule_id, rule_version, rule_text, evidence: dict[str, float], thresholds: dict[str, float], state_run_start, inputs: list[SourceFile(raw_file_id, source, filename, first_ts, last_ts)])`. Source files resolved by joining `input_raw_file_ids` against `daily_bars` (distinct `raw_file_id`, min/max ts) and the raw path on disk for the filename. Non-trading day → `404` with `detail` naming the prior trading day.
- `/quality?from&to` → `QualityResponse(coverage: dict[str, int], rows: list[QualityRow(ts, symbol, source, check, detail)])` from `coverage_summary` and `data_quality`.
- `deps.py`: `get_store() -> DataStore` from `Settings`, overridable in tests with `app.dependency_overrides`.
- `api/openapi.json`: produced by `python -m sigmacurve.api export-openapi`; `tests/api/test_openapi.py::test_committed_schema_is_current` compares `app.openapi()` to the file and fails with the command to run.
- CLI: `python -m sigmacurve.api serve --port 8000` runs uvicorn with CORS allowing `http://localhost:5173`.

- [ ] **Step 1: Write failing tests** with `TestClient` over a `tmp_path` store seeded by a fixture that writes 60 synthetic IDX bars, runs `recompute` and `label_range`: `test_health_lists_tables`, `test_bars_range_and_source_files`, `test_features_known_names_shapes`, `test_features_unknown_name_422_lists_valid`, `test_empty_range_is_200_with_empty_arrays`, `test_labels_returns_runs_not_days`, `test_explain_returns_rule_and_inputs`, `test_explain_non_trading_day_404_names_prior_day`, `test_committed_schema_is_current`, `test_no_non_get_routes`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Full checks PASS**; `mypy` covers `api/` (pydantic plugin not needed with v2).
- [ ] **Step 5: Run against real data** `python -m sigmacurve.api serve` and `curl "http://127.0.0.1:8000/labels?from=2024-01-01&to=2024-12-31"`; a response with a handful of runs is the check. Stop the server.
- [ ] **Step 6: Commit** `feat(api): read-only research API with committed OpenAPI schema`.

---

### Task 8: Console, Timeline and Explain screens

**Files:**
- Create: `web/` from `npm create vite@latest web -- --template react-ts`, then `web/src/api/client.ts` (generated: `npx openapi-typescript ../api/openapi.json -o src/api/schema.d.ts` plus a 30-line typed `fetch` wrapper), `web/src/screens/Timeline.tsx`, `web/src/screens/Explain.tsx`, `web/src/components/{PriceChart,StateBand,FeaturePanel,RangePicker,FeaturePicker}.tsx`, `web/src/lib/{runs.ts,format.ts}`, `web/src/App.tsx`, `web/vite.config.ts` (proxy `/api` → `http://127.0.0.1:8000`), `web/README.md`
- Modify: `.github/workflows/ci.yml` (job `web`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`), `.gitignore` (`web/node_modules`, `web/dist`)
- Test: `web/src/lib/runs.test.ts`, `web/src/components/StateBand.test.tsx` (Vitest + Testing Library)

**Behaviour:**
- Layout follows the design's text sketch: header with symbol (fixed `NIFTY`), `RangePicker` (two date inputs, default last 2 years, presets 1y, 3y, 5y, all), `FeaturePicker` (multi-select from `/features/names`, default `ema_50` and `er_20`).
- `PriceChart`: lightweight-charts candlestick of `/bars`, overlays for features whose name starts with `ema_` or `range_`, sub-panels for the rest (one `FeaturePanel` per selected non-overlay feature, line series, NaN gaps unbroken).
- `StateBand`: a strip under the price aligned to the chart's time scale, one coloured segment per `StateRun` (bullish green, bearish red, range_bound grey, transitioning amber; colours from CSS variables so dark mode works). Hover shows state, start, end and bars.
- Clicking a candle or band segment loads `/labels/explain?ts=` into the `Explain` side panel: state and rule id, the rule text, a table of evidence values against their thresholds (highlight the comparison that decided), `state_run_start`, and the input files list with first and last dates. Below, a line "Working definitions and thresholds are provisional (research doc 6.1)". A link to the Notion hub's Feature Definitions page, URL from `VITE_NOTION_HUB_URL`.
- `runs.ts`: `runsToSegments(runs, visibleFrom, visibleTo)` clips runs to the visible range; `nearestTradingDay(ts, barTimes)` picks the clicked bar.
- Loading and error states are visible text, never a blank chart. Empty `bars` shows "No bars in this range".

- [ ] **Step 1: Scaffold** `web/`, add dependencies (`lightweight-charts`, `openapi-typescript` dev, Vitest, Testing Library), commit `chore(web): Vite React TypeScript scaffold`.
- [ ] **Step 2: Write failing tests** `runs.test.ts` (`clips_runs_to_visible_range`, `nearest_trading_day_prefers_prior`) and `StateBand.test.tsx` (`renders_one_segment_per_run_with_state_class`).
- [ ] **Step 3: Run** `npm test` → FAIL. **Step 4: Implement** the components and screens. **Step 5:** `npm run lint && npm run typecheck && npm test && npm run build` → clean.
- [ ] **Step 6: Run end to end**: API on 8000, `npm run dev` on 5173, open the Timeline for 2020-01-01 to 2020-12-31, click a day in March 2020, read the Explain panel. Take a screenshot into `docs/images/console-timeline-2020.png` for the README.
- [ ] **Step 7: Commit** `feat(web): Timeline and Explain screens`.

---

### Task 9: One-command local run and Vercel-ready build

**Files:**
- Create: `scripts/dev.ps1` (starts API and web dev server in two PowerShell jobs, prints the URL), `web/vercel.json` (SPA rewrite, `VITE_API_BASE` env), `docs/runbook-console.md`
- Modify: `README.md` ("Open the console" section with the two commands and the screenshot)

**Behaviour:** `web` reads `VITE_API_BASE` (default `/api`, proxied in dev). For Vercel: `vercel --cwd web` with `VITE_API_BASE` pointing at the API's public URL once the Mumbai VM (plan 2) serves it behind the shared password from the design; until then the console is local. The runbook says exactly that, so nobody deploys a front end with no backend.

- [ ] **Step 1:** Write the files. **Step 2:** `powershell -File scripts/dev.ps1` opens the console. **Step 3:** `npm run build` output is what Vercel would serve; `npx serve web/dist` plus the API on 8000 still works with `VITE_API_BASE=http://127.0.0.1:8000`.
- [ ] **Step 4: Commit** `docs: console runbook and dev script`.

---

### Task 10: Notion rows and first review request

**Steps (uses the Notion and Slack connectors; nothing in code):**

- [ ] **Step 1:** Add one row per feature in `FEATURES` to the Notion Feature Definitions database (name, formula in words, lookback, calc_version, module path, research doc section).
- [ ] **Step 2:** Add Open Questions SC-Q-11 to SC-Q-13 if absent (threshold values from `labels.yaml`), link SC-Q-15.
- [ ] **Step 3:** Post the `state report` Markdown (distribution, transition matrix, run lengths) and the Timeline screenshot in `#sigmacurve-research`, asking Mohan for the first review: are the four working definitions, as drawn, what he expects for 2016, 2020 and 2024? Create the Review Requests row.
- [ ] **Step 4:** Commit nothing; record the Notion links in `docs/runbook-console.md` and commit `docs: review links`.

Plan 3 is done when the console opens locally on the full history with states drawn, Explain traces any day to its NSE files, CI is green on both jobs, and the review request is with Mohan.

---

## After plan 3

- Plan 2 (live capture on the Mumbai host) runs when the Kite secrets file and the VM exist; its first commit is already in this repo's plan file.
- Plan 3b: ATM IV from the chain, IV minus realised, term structure, absorption features, the Option chain and Data quality screens. Needs plan 2 data.
- Plan 4 as originally scoped collapses into Task 7 here; plan 5 into Tasks 8 and 3b.
