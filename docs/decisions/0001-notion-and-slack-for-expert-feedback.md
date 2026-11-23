# 0001. Notion as research system of record, Slack for expert discussion

Date: 2026-11-23
Outcome: Proceed
Expert agreed: pending

## Context

The research document (section 12.1) requires a research notebook per hypothesis,
a decision record at each milestone and an experiment registry. A subject matter
expert needs a low-friction way to comment on definitions and equations.

## Options considered

1. Notion databases plus a dedicated Slack workspace.
2. GitHub Markdown, Issues and pull-request review.
3. Google Docs with comments plus Slack.
4. Claude Docs as a drafting layer.

## Decision

Option 1. Hypotheses, feature definitions, open questions, decision records and
review requests live in Notion databases. Discussion happens in the SigmaCurve
Slack workspace. This repository holds code, experiments and a copy of each
decision record so the engineering history is readable without Notion.

## Consequences

- Notion hub: https://app.notion.com/p/42160528cfa381f39202e1b9210d67a1
- Every decision record is written twice: Notion row and `docs/decisions/NNNN-*.md`.
- The expert is not a GitHub collaborator for now.
