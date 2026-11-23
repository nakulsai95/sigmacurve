# 0002. Start as a modular monolith

Date: 2026-11-23
Outcome: Proceed
Expert agreed: not required (engineering decision)

## Context

Research document section 10 lists eleven modules and recommends one deployable
application with clean internal boundaries, splitting into services only when
scaling, reliability or ownership justifies it.

## Decision

One Python package, `sigmacurve`, with a sub-package per module:

| Sub-package | Responsibility |
|---|---|
| `data` | Market data ingestion, contract master, snapshots |
| `features` | Returns, trend, momentum, persistence, volatility, structure |
| `state` | State labelling, state probability and transition models |
| `pricing` | Option valuation, Greeks, volatility surface |
| `portfolio` | Positions, cash flows, limits, hedge relationships |
| `scenarios` | Joint spot, volatility, skew, time and liquidity scenarios |
| `hedging` | Candidate generation, hedge tree, recursive search, utility |
| `api` | Recommendation service (FastAPI, later) |

Rules:

- A sub-package may import from those listed above it in this table, never below.
  `features` must not know about `portfolio`; `state` must not know about positions.
- Every feature function records the equation it implements in its docstring and
  points at the Notion feature definition.
- No feature may use data from after its timestamp. Tests assert this where practical.

## Consequences

- Phase 1 work lands in `data`, `features` and `state` only.
- `pricing`, `portfolio`, `scenarios`, `hedging` and `api` stay empty until the
  year-1 gate is passed.
