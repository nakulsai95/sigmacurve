# 0003. The api package is active in year 1

Date: 2026-11-23
Outcome: Proceed
Expert agreed: not required (engineering decision)
Amends: 0002

## Context

Decision 0002 kept `api` empty until the year-1 gate, treating it as the later
recommendation service. The year-1 design adds a web console where the
researcher and the expert inspect features and labels over any date range. The
console needs a backend to read from, and a committed contract lets it be built
against fixtures before real data exists.

## Decision

The `api` package is active in year 1 as a read-only research API. It serves
features, labels, the option chain and data-quality results to the console. It
exports its OpenAPI schema to `api/openapi.json`, which is committed and is the
contract with the console.

The recommendation-service role described in the architecture document stays in
year 2. Nothing in `api` recommends or places a trade.

Import direction is unchanged from 0002: `api` sits last in the table and may
import from every package above it, never the reverse.

## Consequences

- Year 1 active packages are `data`, `features`, `state` and `api`.
  `pricing`, `portfolio`, `scenarios` and `hedging` stay empty until the gate.
- The Pydantic response models and a stub app serving fixtures come first;
  routers against the real store follow.
- This decision amends 0002; the rest of 0002 stands.
