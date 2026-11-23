# SigmaCurve year-1 research platform: design

Date: 2026-11-23
Status: draft for approval
Owner: Nakul (researcher). Reviewer: Mohan (subject matter expert).

## Intent

Turn the Phase 1 research (data quality, feature definitions, state labelling)
into a running system that Nakul and Mohan can look at together. The system
exists to make reviews concrete: pick a date, see the NIFTY price with the
computed features and state labels, click a point and see exactly which
numbers produced that label and where they came from.

It is a research instrument. Nothing it shows is a trading recommendation.
The Trading Decision Engine and the Recursive Hedging Engine are year 2 and
are not built here; their packages stay empty placeholders.

## Goals

1. Capture NIFTY data with no compromise on completeness: official daily
   records, intraday history, and our own live option-chain archive that
   starts accumulating from the first day the capture job runs.
2. Every stored row is traceable: source, ingest time, data version. Every
   feature value is reproducible from stored inputs plus a code version.
3. Features and state labels are computed with no look-ahead, and tests
   prove it.
4. A web console where the researcher and the expert can inspect features
   and labels over any date range.
5. Claude builds everything, in an order that puts the parts that carry
   research risk (data loaders, features, labelling) first and the API and
   console after them, against a committed contract.

## Non-goals (year 1)

- Portfolio entry, recommendations, hedge trees, approvals. Year 2.
- Live trading or order placement of any kind. The code never calls order
  endpoints.
- A model that beats baselines. Year 1 ends with baselines and labels; the
  state model is a stub that returns the label.
- Multi-user auth. The console runs locally or on a single private host
  for two people.

## Anti-goals

- A number on screen that cannot be traced to its input rows. If that
  happens the console has failed, even if the chart looks right.
- A feature that silently uses future data. One such feature invalidates
  every experiment built on it.
- Credentials in the repo, in Notion, or in Slack.

## Constraints

- Python 3.11, modular monolith as in decision 0002. Import direction
  unchanged: state -> features -> data.
- Existing tooling: ruff, mypy strict, pytest, GitHub Actions.
- The capture job and the data store run on an always-on Linux host.
  Nakul's lean: a small VM in the existing Google Cloud project, region
  asia-south1 (Mumbai) for proximity to NSE, with a persistent disk for
  the data root; Railway is the alternative. Everything is written to run
  under a plain path and cron; nothing depends on Windows. Development
  and CI use fixtures only; CI never touches real data.
- Zerodha Kite Connect: about 500 rupees a month, historical candle calls
  rate-limited at 3 per second, access token expires daily and needs a
  manual login once a day.
- NSE bhavcopy: new UDiFF DAT format from July 2026; old CSV archive files
  retired October 2026 but still downloadable for history. Two parsers:
  old CSV for 2015-01 to 2026-06, UDiFF for 2026-07 onwards, both mapped
  to the same curated schema. Daily history target: January 2015 to today.
- Zerodha Kite: daily manual login by Nakul (Zerodha does not permit
  automating it). On a day with no login the capture job runs on the NSE
  public option-chain feed alone and records the day as "kite: missing"
  in the data-quality table. Kite intraday history: as far back as Kite
  serves for the index and futures (about 2015), listed option contracts
  only.

## Approaches considered

1. Daily-only free data, React console. Rejected by Nakul: intraday and
   option-chain depth are required, not optional.
2. Broker API as sole source. Rejected: expired option contracts are not
   available through brokers, so the official daily archive is needed
   anyway, and the research would depend on one vendor.
3. Streamlit dashboard instead of a front end. Rejected: a real UI is
   required and Streamlit does not grow into one.
4. **Chosen: three sources behind one store, FastAPI backend, React
   console.** NSE bhavcopy as the official daily backbone, Zerodha Kite
   for intraday history, and our own scheduled option-chain capture for
   intraday option history going forward. Parquet files queried with
   DuckDB. Front end talks only to the API.

## Data layer

### Sources

| Source | What | Resolution | Cost | Module |
|---|---|---|---|---|
| NSE F&O bhavcopy | All NIFTY futures and options: OHLC, volume, OI, settle. UDiFF files (`BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip`, from about January 2024) from `nsearchives.nseindia.com`, tried first for every date; legacy `foDDMONYYYYbhav.csv.zip` (2015 to 5 July 2024) as fallback on 404. GET only (NSE answers HEAD with 503). See decision 0004. | Daily | Free | `data.nse_download`, `data.nse_bhavcopy` |
| NSE index close | NIFTY 50 and India VIX rows from the per-day `content/indices/ind_close_all_DDMMYYYY.csv` | Daily | Free | `data.nse_index` |
| NSE public option-chain feed | Full NIFTY chain: bid, ask, last, volume, OI, IV, change in OI per strike per expiry. No login. | Polled every 3 minutes, 09:15 to 15:30 IST | Free | `data.nse_chain` |
| Zerodha Kite Connect | NIFTY index and futures candles, listed option contracts; websocket full mode for depth and OI on the captured strikes | 1 minute candles; websocket ticks | ~500 INR/month | `data.kite` |
| Own capture job | Combines the two rows above into one `option_chain` snapshot per tick | Every 3 minutes | Own compute | `data.chain_capture` |
| Paid vendor backfill (optional, later) | Expired option intraday history before capture started | 1 minute | Quote needed | `data.vendor_backfill` |

### Store

- Root: `SIGMACURVE_DATA_ROOT` environment variable, default
  `D:/sigmacurve-data`. Never inside the repo.
- Layout: `raw/<source>/<yyyy>/<mm>/<original file>` kept byte-for-byte as
  downloaded (never overwritten, per the research doc), and
  `curated/<table>/<yyyy>/<mm>/*.parquet` as normalised tables.
- Tables: `instruments`, `daily_bars`, `intraday_bars`, `option_chain`,
  `feature_snapshots`, `state_labels`, `data_quality`. Every curated row
  has `source`, `ingested_at`, `data_version`, and `raw_file_id` (SHA-256
  of the raw file it was parsed from). That is the provenance unit: the
  Explain panel lists raw files and date ranges, not individual lines.
- Year 1 symbol: NIFTY only. The `symbol` column and API parameter exist
  so BANKNIFTY can be added without a schema change.
- Timeframes: daily bars are first-class; every feature and label is
  defined on daily bars. Intraday bars and chain snapshots feed the
  absorption and volatility features, which aggregate to one value per
  trading day. Intraday-resolution labels are out of scope for year 1.
- Query engine: DuckDB reading Parquet directly. No database server in
  year 1. Postgres is a possible year-2 move and nothing in the API shape
  prevents it.
- Contract master: one `instruments` table built from bhavcopy and the Kite
  instrument dump, with symbol, type, strike, expiry, lot size, and the
  date range the contract was listed. Lot-size changes are versioned rows.

### Capture job

- A separate process (`python -m sigmacurve.data.chain_capture`) run by
  cron on the always-on host on trading days. Scope per tick: all expiries
  within the next 60 days, strikes within 10 percent of spot (about 400
  contracts), well inside Kite's websocket limit of 3000 instruments.
  Primary feed is the NSE public chain endpoint (no login); Kite websocket
  adds depth and tick-level OI when a token is present.
- Kite access token lives in `$SIGMACURVE_SECRETS/kite.json`, written by
  the `sigmacurve kite-login` command, which prints a login URL for Nakul
  to open each trading morning and receives the callback.
  Claude never types or sees credentials.
- Writes one Parquet file per capture tick to `raw/chain_capture/...` and
  appends to the curated `option_chain` table at end of day.
- Holiday calendar from NSE; missed ticks are logged as gaps, never filled.

### Implied volatility

NSE files do not carry IV. Computed from Black-Scholes using the stored
option price, the matching index value, the risk-free rate from a config
file, and time to expiry from the contract master. Stored with
`calc_version`. The NSE chain feed carries its own IV; both are kept and
compared as a data-quality check.

## Features and labels (year 1 scope)

Implemented in `features/` and `state/`, each with tests first and a row in
the Notion Feature Definitions database.

- Returns: simple, log (done).
- Persistence: net displacement, total movement, Efficiency Ratio, rolling
  ER, directional velocity (done).
- Trend: EMA, regression slope and its standard error, price relative to
  moving averages, higher-high / higher-low structure.
- Momentum: z-score of returns, rate of change.
- Volatility: realised volatility over lookbacks, ATM IV from the chain,
  IV minus realised, term structure slope.
- Absorption: volume at price levels, OI change by strike, from the capture
  job and bhavcopy.
- Structure: range detection (acceptance above / below), distance to recent
  high and low.
- State labels: a rule-based labeller producing the four operational
  states from the research doc (bullish, bearish, range-bound,
  transitioning), computed on daily bars strictly from past data at each
  point. Inputs: rolling Efficiency Ratio, regression slope with its
  standard error, and range acceptance (close held above or below the
  trailing range for N bars). Thresholds live in `config/labels.yaml` and
  mirror Notion Open Question rows. The "transitioning" sub-structure
  stays open (SC-Q-15). The `labels/explain` response names the rule id
  that fired and the feature values it compared.
- Baselines: majority-class and trailing-persistence baselines so later
  models have something to beat.

All features take explicit lookbacks and return arrays aligned to the input
timestamps with NaN where the lookback is incomplete. No feature imports
anything from `state/`.

## Backend

- FastAPI app in `api/`, one router per area: `instruments`, `bars`,
  `chain`, `features`, `labels`, `quality`.
- Endpoints are read-only over the curated store. Example shape:
  `GET /features?symbol=NIFTY&from=2025-01-01&to=2025-06-30&names=er_20,ema_50`
  returns timestamps plus one array per feature with the `calc_version`.
  `GET /labels/explain?symbol=NIFTY&ts=...` returns the label, the feature
  snapshot used, the rule that fired, and the source file ids of the
  inputs. This is the traceability endpoint the console depends on.
- OpenAPI schema is exported to `api/openapi.json` and committed. It is the
  contract between the backend and the front end.
- Compute on request for small ranges; precomputed `feature_snapshots` for
  the full history, refreshed by a `sigmacurve recompute` command whenever
  a feature's `calc_version` changes.
- Order of work on the contract: Claude writes the Pydantic response
  models, a stub FastAPI app that serves fixtures, and the exported
  `openapi.json` first, then implements the routers against the real store
  and the console against the schema. Decision 0002 is amended
  (0003) to make `api` active in year 1 as a read-only research API; the
  recommendation service role stays year 2.

## Console (front end)

- `web/` at the repo root: React, TypeScript, Vite. Charting with
  lightweight-charts for price and overlays, Plotly for the option chain
  surface. Talks only to the API through a generated client from
  `openapi.json`.
- Screens:
  1. **Timeline.** Symbol and date range picker. Price chart with selected
     features as overlays or sub-panels. State labels as a coloured band
     under the price. Clicking a bar opens the Explain panel.
  2. **Explain panel.** For the clicked timestamp: the label, each feature
     value with its lookback, the rule that fired, and the source rows
     (file, line) behind each input. Link to the Notion feature definition.
  3. **Option chain.** For a date and time: strikes by expiry with OI, IV,
     volume; IV smile and term structure plots; OI change since the
     previous capture.
  4. **Data quality.** Per source: coverage calendar, gaps, stale quotes
     detected, IV disagreements between computed and Kite values.
- No login in year 1. Runs on localhost. If it is ever hosted, it goes
  behind a single shared password at the reverse proxy, not in the app.

Text sketch of the Timeline screen:

```
 NIFTY  [2025-01-01] to [2025-06-30]   Features: [er_20 x] [ema_50 x] [+]
 ------------------------------------------------------------------------
 |  price with ema_50 overlay                                           |
 |                                                                      |
 ------------------------------------------------------------------------
 |  er_20 sub-panel                                                     |
 ------------------------------------------------------------------------
 |  state band:  ####bull####  ~~trans~~  ====range====  ##bull##       |
 ------------------------------------------------------------------------
 Explain (2025-03-14): Range-bound. er_20 = 0.21 (< 0.30), slope_20 se ...
   inputs: daily_bars 2025-02-14..2025-03-14 from nse_bhavcopy ...
```

## Work split

| Area | Who | Why |
|---|---|---|
| Data loaders, store, capture job, contract master | Claude | Research risk: provenance, no overwrite, format changes |
| Features, labels, baselines, no-look-ahead tests | Claude | Research risk: correctness decides every experiment |
| IV computation | Claude | Numerical correctness, tested against known values |
| FastAPI routers and OpenAPI export | Claude, from the committed contract | Well-specified once the store and feature signatures exist |
| React console, all four screens | Claude | Visual, well-specified by the OpenAPI schema and this doc |
| Data quality screen rules | Claude | |
| CI, repo hygiene | Either | |

Cursor is no longer available, so every area above is Claude's. Work is still tracked as one GitHub issue per endpoint or screen, with the schema it consumes, acceptance criteria and the test command.

## Order of delivery

1. Store and contract master, NSE bhavcopy and index loaders, data quality
   checks. First real data on disk.
2. Kite login command and intraday history loader. Capture job running on
   the next trading day.
3. Trend, momentum, volatility features with tests. IV computation.
4. Rule-based labeller and baselines.
5. API routers and OpenAPI export.
6. Console screens 1 and 2 (Timeline, Explain). Then 3 and 4.
7. First review session with Mohan on the console.

Every step is Claude. Steps 5 and 6 follow once 1 to 4 expose
stable signatures. Steps 5 and 6 can start on fixtures as soon as the
OpenAPI contract is committed, before real data exists.

## Data quality definitions (defaults, Claude's call, revisable in Notion)

- Missing trading day: any NSE trading day with no daily bar. Zero
  tolerance; listed, never filled.
- Stale quote: a chain row whose last price and OI are unchanged for 5
  consecutive ticks during market hours while the index moved.
- IV disagreement: computed IV differs from NSE IV by more than 2
  volatility points for an ATM contract.
- Kite missing: a trading day with no Kite token; chain stored from NSE
  only.
- Step 1 is done when the coverage calendar shows every trading day since
  2015-01-01 for daily bars with zero missing, and the quality table
  explains every gap that remains in other sources.

## Left to the builder

- Exact Parquet partitioning and DuckDB view definitions.
- Which charting library wins in practice; both named above are
  acceptable.
- Retry and back-off details for NSE downloads and Kite rate limits.
- The exact rule thresholds for the labeller, which go into a config file
  and a Notion Open Question, not into code constants.

## Open items for Nakul

- Confirm Kite Connect subscription is active and the app is created at
  developers.kite.trade (redirect URL can be http://127.0.0.1:5000/callback
  for the login command).
- Create the capture host (GCP VM in asia-south1 or Railway) before step
  2; the deploy script in `deploy/` will target a plain Debian box.
- Whether to ask vendors for an expired-options backfill quote now or
  after the capture job has run for a month.
