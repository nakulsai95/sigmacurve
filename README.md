# SigmaCurve

Market-state estimation, trading decision support and recursive options hedging
research for NIFTY. A three-year, evidence-gated programme. Nothing in this
repository is a trading recommendation.

> We will not ask whether a model looks intelligent. We will ask what it
> measures, why that measurement should matter, how it was tested, where it
> fails, whether it survives realistic costs and whether it improves decisions
> on unseen data.

## Where things live

| What | Where |
|---|---|
| Hypotheses, feature definitions, open questions, review requests | Notion hub: https://app.notion.com/p/42160528cfa381f39202e1b9210d67a1 |
| Discussion with the subject matter expert | Slack workspace `sigmacurve`, channel `#sigmacurve-research` |
| Research document v1.0 and week-1 learning log | `docs/research/` (copy) and Notion (commentable) |
| Architecture diagrams | [`docs/architecture.md`](docs/architecture.md) |
| Decision records | [`docs/decisions/`](docs/decisions/) |
| Experiment records | `research/experiments/`, template in [`docs/experiments/TEMPLATE.md`](docs/experiments/TEMPLATE.md) |
| Code | `src/sigmacurve/` (modular monolith, see decisions 0002 and 0003) |
| Data root (raw files, curated tables), never in the repo | `SIGMACURVE_DATA_ROOT`, default `D:/sigmacurve-data` |
| NSE sources | [`docs/decisions/0004-nse-data-sources.md`](docs/decisions/0004-nse-data-sources.md) |

Data commands (each takes `--root PATH` to override the data root):

```powershell
python -m sigmacurve.data ingest --from 2024-01-01 --to 2024-01-31
python -m sigmacurve.data instruments
python -m sigmacurve.data quality --from 2024-01-01 --to 2024-01-31
```

`ingest` is resumable: days whose raw file is already stored are read from disk,
not downloaded again. It exits 1 when any day ended `failed` or `invalid_content`;
every outcome other than ingested is also written to the `ingest_log` table.

## Status

Phase 1, year 1: data quality, feature definitions, state labelling. Only
`data`, `features`, `state` and `api` (read-only research API, decision 0003)
are active. The other packages are placeholders
until the year-1 gate is passed.

Data layer implemented: store with provenance (no overwrite of raw files),
trading calendar, legacy and UDiFF bhavcopy parsers, index parser, contract
master with lot-size history, idempotent ingest, and quality checks.

Features implemented and tested so far (each maps to a row in the Notion Feature
Definitions database):

- `features.returns`: simple and log returns (section 5.1)
- `features.persistence`: net displacement, total absolute movement,
  Efficiency Ratio, rolling Efficiency Ratio, directional velocity
  (learning log, session 2)

## Principles enforced in code

- A feature at time t uses only information available by t. Tests assert this.
- Every feature docstring states the equation and the known limitation.
- Correlated indicators are documented as such; they are not independent evidence.
- No experiment is promoted on a headline number. Uncertainty and sample size go
  in the experiment record.

## Development

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
ruff check .
mypy
```

## Workflow

1. Hypothesis or feature goes into Notion first, with "what would disprove it".
2. Expert review via a Review Request. Disagreements go to Slack, decisions to a
   Decision Record (Notion row plus `docs/decisions/`).
3. Tests first, then code, then an experiment record.
4. Milestone gates are evidence-based. See the roadmap in `docs/architecture.md`.
