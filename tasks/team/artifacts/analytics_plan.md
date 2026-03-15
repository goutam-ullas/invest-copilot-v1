# Analytics Plan — Sprint 2
_Author: Analytics role. Date: 2026-03-15._

---

## North Star Metric

**G1: Conviction Accuracy** — % of high-conviction BUY calls (conviction ≥ 70) that beat SPY over a 90-day holding period.

Target: ≥ 60% (top-10% institutional benchmark)
Current baseline: measure after Sprint 2 deployment (see eval_baseline_2026-03-15.md)

---

## Metrics Framework

### Tier 1 — Eval Gates (automated, run nightly)

| Metric | Symbol | Definition | Target | Failure threshold |
|---|---|---|---|---|
| Conviction accuracy | G1 | % BUY (≥70 conv) beats SPY over 90d | ≥60% | <50% = P0 incident |
| Signal freshness | G6 | Analyst data <48h stale | 100% | <95% = warning |
| Evidence depth | G2 | Avg docs per analyzed symbol | ≥5 | <3 = flag |
| Target coverage | G3 | % symbols with available valuation target | ≥60% | <40% = flag |
| Data quality | G4 | Avg data quality score (0-100) | ≥70 | <60 = flag |
| Overall holistic | G-overall | Weighted composite of G1-G6 | ≥80/100 | <70 = warning |

### Tier 2 — Product Metrics (weekly review)

| Metric | Definition | Target |
|---|---|---|
| Trial activation rate | % signups who start 14-day trial | >60% |
| Trial → paid conversion | % trials converting to paid by day 14 | >25% |
| D7 retention (Investor) | % Investor users still active on day 7 | >70% |
| D30 retention (Investor) | % Investor users still active on day 30 | >50% |
| Chat messages per active user per week | Advisor engagement proxy | ≥3 |
| Portfolio upload rate (new users) | % new signups who upload/connect portfolio | >50% |
| Upgrade rate (Starter → Investor) | % Starter users upgrading within 30 days | >15% |
| Annual plan selection rate | % new paying users choosing annual | >30% |

### Tier 3 — Quality Signals (monthly review)

| Metric | Definition | Notes |
|---|---|---|
| Forensic cap hit rate | % analyses where forensic cap applied | Monitor for systematic over-penalization |
| Sector headwind penalty rate | % POSITIVE calls with sector headwind | Should be <20% of BUY calls |
| Consensus disagreement rate | % calls where model disagrees with street | Track correlation with actual outcomes |
| Evidence floor hit rate | % analyses capped due to < 5 docs | Should decrease as doc ingestion improves |
| Conviction distribution | % of calls in each conviction bucket | Watch for distribution collapse |

---

## Eval Infrastructure (already built)

- `GET /engines/ops/conviction-accuracy` — G1 calculation
- `GET /engines/ops/eval/holistic?quick=true` — full G1-G6 holistic score
- `GET /engines/ops/eval/calibration` — calibration eval (shadow + offline modes)
- `app/evals/eval_runner.py` — batch eval runner
- `app/evals/conviction_accuracy.py` — G1 calculation engine

---

## Measurement Protocol

### Sprint 2 Eval Protocol
1. **Pre-deployment baseline**: run holistic eval, record all G1-G6 scores
2. **Deploy B7-B10 conviction improvements**
3. **Post-deployment delta**: re-run eval, compare to baseline
4. Document actual improvement vs expected (+13-20% from plan estimates)

### Ongoing Monthly Review
- Run offline eval on matured 90-day cohorts (minimum 30 BUY calls that have matured)
- Compare this month vs prior month vs baseline
- Flag any regression in G1 < 55% as P1 incident

### User Cohort Tracking
- Define eval cohort at signup: `eval_cohort_user_ids`
- Include both organic and synthetic users (screener top symbols)
- Minimum 60-day cohort age before using for offline eval

---

## User Events Tracking

Track these events via `user_events` table (existing infrastructure):

| Event | Trigger | Properties |
|---|---|---|
| `trial_started` | User activates 14-day trial | tier, user_id, source |
| `trial_converted` | Trial → paid subscription | tier, days_remaining |
| `upgrade_gate_shown` | UpgradeGate component rendered | feature, required_tier |
| `upgrade_clicked` | User clicks "Upgrade" in gate | feature, from_tier, to_tier |
| `portfolio_uploaded` | CSV or broker connect | source (csv/plaid/schwab) |
| `advisor_chat_sent` | Message sent to Alex | message_length, streaming |
| `conviction_viewed` | User opens stock panel | symbol, conviction_score |
| `thesis_viewed` | User opens thesis tab | symbol |
| `insights_viewed` | User sees advisor brief | insight_count |

---

## A2: Baseline Measurement Steps

See `reports/eval_baseline_2026-03-15.md` for actual measurements.

Steps:
1. `curl -X GET https://[api-host]/engines/ops/conviction-accuracy`
2. `curl -X GET https://[api-host]/engines/ops/eval/holistic?quick=true`
3. Record all G1-G6 scores before any Sprint 2 changes are deployed
4. After deploying B7-B10: re-run and record delta
5. Target: G1 ≥ 60%, overall ≥ 80/100
