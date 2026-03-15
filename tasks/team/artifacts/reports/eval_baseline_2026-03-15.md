# Eval Baseline — 2026-03-15
_Author: Analytics role. Sprint 2 pre-deployment baseline._

---

## Status

**Baseline measurement pending production deployment.**

This file documents the measurement protocol. Actual G1-G6 scores must be populated by running the eval against the production database after Sprint 2 backend is deployed to Fly.io.

---

## How to Populate This Baseline

```bash
# From Fly.io or with production env vars set:
curl -H "X-API-Key: $SERVICE_API_KEY" \
  "https://[api-host]/engines/ops/conviction-accuracy" \
  | jq '.'

curl -H "X-API-Key: $SERVICE_API_KEY" \
  "https://[api-host]/engines/ops/eval/holistic?quick=true" \
  | jq '.'
```

---

## Pre-Sprint 2 Baseline (to be filled in)

_Run before deploying B7-B10 conviction improvements._

| Metric | Value | Timestamp |
|---|---|---|
| G1 — Conviction accuracy (≥70 BUY vs SPY, 90d) | TBD | — |
| G2 — Avg evidence docs per symbol | TBD | — |
| G3 — Target coverage % | TBD | — |
| G4 — Avg data quality score | TBD | — |
| G6 — Signal freshness (% < 48h) | TBD | — |
| G-overall holistic score | TBD | — |
| Mature BUY calls in eval cohort | TBD | — |
| Analysis run coverage (% of screener top 100) | TBD | — |

---

## Post-Sprint 2 Delta (to be filled in)

_Run after deploying B7-B10 conviction improvements._

| Metric | Pre-Sprint 2 | Post-Sprint 2 | Delta | Target |
|---|---|---|---|---|
| G1 — Conviction accuracy | TBD | TBD | TBD | ≥60% |
| G-overall holistic | TBD | TBD | TBD | ≥80/100 |

---

## Expected Improvements from B7-B10

Based on Sprint 2 plan estimates:

| Change | Est. G1 gain |
|---|---|
| B7: Forensic cap (Beneish M / Piotroski F) | +5-7% |
| B8: Evidence floor tightening (< 3 → cap 50, < 5 → cap 60) | +3-5% |
| B9: Sector momentum penalty (headwind -15, tailwind +8) | +3-5% |
| B10: Consensus disagreement penalty (street divergence -15 to -20) | +2-3% |
| **Total estimated gain** | **+13-20%** |

Note: gains are cumulative and non-additive due to interaction effects. Actual delta may vary.

---

## Eval Cohort Description

- **User scope**: All users in `eval_cohort_user_ids` (see `app/engines/eval_cohort_provision.py`)
- **Symbol universe**: Top 200 from screener + all user portfolio holdings
- **Maturity requirement**: BUY call made ≥90 days ago with available SPY price history
- **Minimum cohort size**: 30 mature BUY calls required for G1 to be meaningful
- **SPY benchmark**: 3-month SPY total return as baseline

---

## Interpretation Guide

| G1 Score | Interpretation |
|---|---|
| ≥ 70% | Top 5% institutional — exceptional |
| 60-70% | Top 10% institutional — target zone |
| 50-60% | Coin flip range — needs improvement |
| < 50% | Below random — critical failure |

A G1 of exactly 50% means the conviction scores provide zero alpha vs a random BUY strategy. The goal is to demonstrate that conviction ≥ 70 calls genuinely predict outperformance.
