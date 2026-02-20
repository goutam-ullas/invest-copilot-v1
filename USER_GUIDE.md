# Onyx User Guide

This guide is for investors using the web app.

## What Onyx Does
- Turns your goals into an explicit investor policy statement (IPS).
- Generates personalized stock recommendations aligned to your IPS.
- Shows evidence and risk context for each recommendation.
- Lets you challenge recommendations and feed feedback into evaluation loops.

## Core Workflow (Simple Mode)
1. Sign in.
2. Select workspace region (`US` or `India`).
3. Complete `Investor policy (IPS) and constraints`.
4. Click `Save IPS`.
5. Click `Generate Recommendations` (or `Run Personalized Pipeline`).
6. Review recommendations and decision trace.
7. Submit feedback (`Agree`, `Disagree`, `Not sure`) with reason tags.

## Understanding Recommendation Cards
Each recommendation includes:
- `Action`: BUY/HOLD/SELL.
- `Confidence`.
- `Position` size suggestion.
- `Freshness` badge.
- `Quality` badge.
- `Why this fits your goals`.
- `Why now`.
- `Industry context`.
- `Management context`.
- `Key risks`.
- `Falsifiers` (what would invalidate the thesis).
- `Monitoring triggers` (what to watch next).
- `Citations` (evidence references).

## Decision Trace
`Why other names were not selected` shows candidates that did not pass final ranking/gates and the reasons they were excluded.

## Feedback Loop
Use `Challenge this recommendation` on each card:
- Verdict: `Agree`, `Disagree`, `Not sure`.
- Add reason tags (goal fit, valuation, risk, timing, evidence quality, portfolio overlap).
- Add optional notes.

This feedback is stored and used by evaluation jobs.

## Advanced Mode
- Default is simplified UX.
- Click `Show Advanced` for analyst tuning, source health, additional idea panels, and deeper controls.

## Troubleshooting
- `Session expired. Please sign out and sign back in.`:
  - Your auth token is stale or invalid. Sign out and sign in again.
- `No personalized recommendations yet`:
  - Save IPS first, then run the personalized pipeline.
- Missing or stale recommendation details:
  - Refresh and rerun pipeline after shared data refresh (ops-controlled).

## Important Notes
- Onyx is evidence-first research software, not guaranteed performance.
- Outputs are informational and should be combined with your own judgment.
