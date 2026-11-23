# SigmaCurve Slack workspace: channel plan and expert onboarding

Workspace: sigmacurve.slack.com
Notion hub: https://app.notion.com/p/42160528cfa381f39202e1b9210d67a1

Expert: Mohan Dusanapudi (Slack user U0CL139PZT7).

## Channels (created 2026-11-23)

| Channel | ID | Purpose | Members |
|---|---|---|---|
| #sigmacurve-research | C0CL74S82AW | Main discussion with the expert. One thread per review request or open question. | Nakul, Mohan |
| #review-queue | C0CL96VS2AD | Automated posts only: new Review Requests and new comments from Notion. Keeps the main channel clean. | Nakul, Mohan, Notion integration |
| #decisions | C0CL13HNR8T | One message per Decision Record, so the history is readable without opening Notion. | Nakul, Mohan |
| #experiments | C0CL74SV9T4 | Later, when code exists: experiment results, model registry updates, CI output. | Nakul |

Welcome message posted in #sigmacurve-research, channel guides pinned-style as first message in each, DR-0001 posted in #decisions.

Keep #general for logistics only.

## Connect Notion to Slack

1. In Slack: Apps, search "Notion", install the official Notion app in the sigmacurve workspace.
2. In Notion, open the Review Requests database, click the three dots, then Automations, then New automation.
   Trigger: Page added. Action: Send Slack notification to #review-queue, include Request, Reviewer, Due, What to review.
3. Repeat on Review Requests with trigger "Status edited to Reviewed", posting Verdict and Reviewer summary to #sigmacurve-research.
4. In Notion, open the hub page, Share, then Invite your expert by email with "Can comment" on the hub (or "Can edit" if you want suggested edits).
5. Ask the expert to connect Notion in Slack (Notion app, Connect) so comment mentions reach them in Slack.

## Weekly cadence

- Monday 09:00: a message in #sigmacurve-research listing open reviews (copy from the "Open reviews" table on the hub).
- Fortnightly 45-minute call for definitions that need live discussion. Agenda = rows in Open Questions marked "Blocks Phase 1".
- After each call: one Decision Record per decision, posted to #decisions.

## Welcome message for the expert (paste into a DM or #sigmacurve-research)

Hi, and thank you for agreeing to review SigmaCurve.

The project is a three-year research programme on NIFTY market-state estimation, options decisions and recursive hedging. Nothing in it is a trading rule yet. Your role is to tell us where our definitions, assumptions and hypotheses are wrong or untestable.

Everything lives in one Notion hub: https://app.notion.com/p/42160528cfa381f39202e1b9210d67a1

How feedback works:
1. The "Review Requests" table on the hub lists what I would like you to look at, with 2 to 3 specific questions per request.
2. Comment inline in Notion on the exact sentence or equation. Use "Suggest edits" if you want to rewrite a definition.
3. When done, set the request's Status to "Reviewed" and pick a verdict: Agree, Agree with changes, Disagree, or Needs discussion.
4. Anything that needs a back-and-forth goes here in #sigmacurve-research. Decisions get written up in "Decision Records".

Two reviews are waiting now:
- The central hypothesis and the four-state model (bullish / bearish / range-bound / transitioning).
- The week-1 definitions: trend vs price change, Efficiency Ratio, direction vs persistence, and the price / open-interest interpretations.

There is no deadline pressure on the first pass. I would rather have one sharp disagreement than ten polite agreements.

## Slack connector in Claude

Reconnected to the sigmacurve workspace on 2026-11-23. If it ever points at another workspace again: Claude settings, Connectors, Slack, disconnect, reconnect and choose sigmacurve in Slack's authorisation screen, then start a new session.
