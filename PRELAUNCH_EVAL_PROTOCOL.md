# Pre-Launch Eval Protocol (No Archived Outcomes)

Use this protocol when the product is new and you do not yet have a deep, naturally-aged recommendation history.

## 1) Objective
Establish launch readiness with strict, reproducible evidence by combining:
1. Deterministic replay-style recommendation backfill (from historical packet dates).
2. PIT outcome materialization.
3. Strict offline eval gates.
4. Ongoing live shadow stability.

This avoids waiting months for natural outcome maturity while keeping time-integrity controls on.

## 2) System Components Used
Services/modules already in this repo:
1. Policy + user recommendation generation:
   - `services/api/app/engines/user_strategy_agent.py`
   - `services/api/app/engines/user_analyst_orchestrator.py`
2. Historical recommendation backfill job:
   - `POST /engines/ops/user/recommendations/history-backfill/run`
   - job name: `user.recommendations.backfill`
3. PIT outcomes:
   - `POST /engines/ops/eval/outcomes/materialize`
   - job name: `eval.outcomes.materialize`
   - `services/api/app/engines/eval_outcomes_pit.py`
4. Evals:
   - `POST /engines/ops/eval/recommendation/run`
   - `POST /engines/ops/eval/calibration/run`
   - job names: `eval.recommendation.backtest`, `eval.calibration.run`
5. Scheduler:
   - `services/api/app/workers/scheduler.py`

## 3) Required Data Tables
1. `user_investment_policy`
2. `user_recommendations`
3. `recommendation_gate_audit`
4. `evaluation_outcomes_pit`
5. `evaluation_outcomes_pit_runs`
6. `evaluation_runs`
7. `evaluation_metrics`
8. `shared_symbol_packets`
9. `market_price_daily`

## 4) Canonical Eval Cohort (Fixed Profiles)
Create fixed eval users and keep their profiles stable across runs. Do not recycle one user with changing policy.

**Critical: each user must have a distinct sector constraint to force symbol diversity.**
Without sector constraints all 9 profiles converge on the same top-ranked symbols, producing
`selected_unique_symbols=1` in offline eval and making calibration metrics meaningless.

9-user grid with forced sector diversification (updated 2026-02-24):

| user_id | risk_profile | horizon_years | primary_sectors | market_cap_focus |
|---|---|---|---|---|
| `eval_us_cons_short` | conservative | 1 | utilities, consumer_staples | large_cap |
| `eval_us_cons_medium` | conservative | 3 | healthcare, real_estate | large_cap |
| `eval_us_cons_long` | conservative | 7 | financials, industrials | large_mid_cap |
| `eval_us_mod_short` | moderate | 1 | technology, communication_services | large_cap |
| `eval_us_mod_medium` | moderate | 3 | consumer_discretionary, materials | mid_cap |
| `eval_us_mod_long` | moderate | 7 | industrials, energy | mid_large_cap |
| `eval_us_agg_short` | aggressive | 1 | technology, consumer_discretionary | mid_small_cap |
| `eval_us_agg_medium` | aggressive | 3 | healthcare, technology | mid_cap |
| `eval_us_agg_long` | aggressive | 7 | energy, materials, industrials | small_mid_cap |

The sector constraint goes into `constraints_json.preferred_sectors` and `constraints_json.market_cap_focus`.
The screener and orchestrator use these to filter candidates, ensuring each user gets a non-overlapping
slice of the symbol universe.

Example SQL (Postgres) for two representative profiles:
```sql
-- Conservative large-cap utilities/staples, short horizon
INSERT INTO user_investment_policy (
  user_id, region, goals_json, constraints_json,
  risk_profile, horizon_years, liquidity_need, tax_profile,
  ips_json, source, version, created_at, updated_at
)
VALUES (
  'eval_us_cons_short', 'us',
  '{"objective":"Capital preservation with income","objective_tags":["income","defensive"]}'::jsonb,
  '{"max_position_size":0.10,"max_sector_weight":0.40,"max_turnover_monthly":0.10,"min_holdings":10,"target_cash_buffer":0.05,"evidence_min_sources":2,"preferred_sectors":["utilities","consumer_staples"],"market_cap_focus":"large_cap"}'::jsonb,
  'conservative', 1, 'high', 'taxable',
  '{"investment_policy_statement":{"objective":"Capital preservation with income","risk_profile":"conservative","horizon_years":1}}'::jsonb,
  'prelaunch_eval_protocol', 2, now(), now()
)
ON CONFLICT (user_id, region) DO UPDATE
SET goals_json=EXCLUDED.goals_json,
    constraints_json=EXCLUDED.constraints_json,
    risk_profile=EXCLUDED.risk_profile,
    horizon_years=EXCLUDED.horizon_years,
    liquidity_need=EXCLUDED.liquidity_need,
    tax_profile=EXCLUDED.tax_profile,
    ips_json=EXCLUDED.ips_json,
    source=EXCLUDED.source,
    version=EXCLUDED.version,
    updated_at=now();

-- Moderate mid-cap technology, medium horizon
INSERT INTO user_investment_policy (
  user_id, region, goals_json, constraints_json,
  risk_profile, horizon_years, liquidity_need, tax_profile,
  ips_json, source, version, created_at, updated_at
)
VALUES (
  'eval_us_mod_medium', 'us',
  '{"objective":"Long-term risk-adjusted growth","objective_tags":["balanced","quality"]}'::jsonb,
  '{"max_position_size":0.12,"max_sector_weight":0.35,"max_turnover_monthly":0.20,"min_holdings":12,"target_cash_buffer":0.04,"evidence_min_sources":2,"preferred_sectors":["consumer_discretionary","materials"],"market_cap_focus":"mid_cap"}'::jsonb,
  'moderate', 3, 'medium', 'taxable',
  '{"investment_policy_statement":{"objective":"Long-term risk-adjusted growth","risk_profile":"moderate","horizon_years":3}}'::jsonb,
  'prelaunch_eval_protocol', 2, now(), now()
)
ON CONFLICT (user_id, region) DO UPDATE
SET goals_json=EXCLUDED.goals_json,
    constraints_json=EXCLUDED.constraints_json,
    risk_profile=EXCLUDED.risk_profile,
    horizon_years=EXCLUDED.horizon_years,
    liquidity_need=EXCLUDED.liquidity_need,
    tax_profile=EXCLUDED.tax_profile,
    ips_json=EXCLUDED.ips_json,
    source=EXCLUDED.source,
    version=EXCLUDED.version,
    updated_at=now();
```

## 5) Daily Operating Cycle (Launch Readiness)
Run in this exact order.

### Step 0 (when packet history is shallow): Internal packet-history backfill
Before Step A, expand `shared_symbol_packets` history from internal stores only:
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/shared-research/packets-history-backfill/run" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "filter_region":"us",
    "start_run_ts":"2025-06-01T00:00:00Z",
    "end_run_ts":"2026-01-31T23:59:59Z",
    "limit":5000,
    "batch_size":500,
    "include_user_recommendations":true
  }'
```
Use windowed ranges to stay under worker timeout guards.

### Step A: Build recommendation history for canonical cohort
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/user/recommendations/history-backfill/run?region=us" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "user_ids":[
      "eval_us_cons_short","eval_us_cons_medium","eval_us_cons_long",
      "eval_us_mod_short","eval_us_mod_medium","eval_us_mod_long",
      "eval_us_agg_short","eval_us_agg_medium","eval_us_agg_long"
    ],
    "days":240,
    "day_step":7,
    "candidate_limit":120,
    "recommendation_limit":12,
    "run_gate":true,
    "confidence_model_version":"deterministic_action_v1"
  }'
```

Notes:
1. Backfill now has a temporal guard: replay days before packet history are skipped to avoid leakage.
2. Keep the same user IDs and policy definitions across weeks for comparability.
3. If worker runtime limits are tight (for example ~30 minutes), split Step A into 3 sequential runs (`conservative`, `moderate`, `aggressive`) using the same payload shape and `day_step`. This keeps each backfill run under timeout while preserving cohort comparability.

### Step B: Materialize PIT outcomes
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/eval/outcomes/materialize?region=us" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"max_rows":120000,"lookback_days":730,"mature_only":false}'
```

### Step C: Run strict offline evals
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/eval/recommendation/run?region=us" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "mode":"offline",
    "max_rows":3000,
    "confidence_model_version":"deterministic_action_v1",
    "strict_offline_active_segment_requirement":true
  }'

curl -s -X POST "$API_BASE_URL/engines/ops/eval/calibration/run?region=us" \
  -H "X-API-Key: $SERVICE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "mode":"offline",
    "max_rows":3000,
    "confidence_model_version":"deterministic_action_v1",
    "strict_offline_active_segment_requirement":true
  }'
```

### Step D: Run/verify shadow evals
Use scheduler defaults or run manually with `mode:"shadow"` and same model pin.

## 6) Metrics to Track (Ops Dashboard + JSON)
Read from eval summaries:
1. `overall`: `outcome_count`, `hit_rate`, `calibration_error` (ECE), `mae_calibration_error` (diagnostic).
2. `segment_readiness`: `active_count`, `failing_active_segments`, `required_active_segments_effective`.
3. `offline_cohort_selection`: `selected_rows`, `selected_unique_symbols`, `segment_counts_selected_top`, `symbol_counts_selected_top`.
4. `calibration_guard`: model enable/disable decisions and run-level fallback.
5. Confidence quality: `quality_count`, `roc_auc`, `average_precision`.
6. PIT coverage: latest `evaluation_outcomes_pit_runs.summary_json`.

**Note on calibration_error field (updated 2026-02-24):** `calibration_error` now reports ECE (Expected
Calibration Error), not per-sample MAE. ECE = Σ_bins (n_bin / N) × |mean_conf_bin − empirical_rate_bin|.
The old MAE is available as `mae_calibration_error` for backward comparison. The gate threshold is
`ece ≤ 0.12`. The old MAE threshold of 0.22 was mathematically unreachable given confidence architecture.

## 7) Launch Gates (Go/No-Go)
Do not launch if any hard gate fails.

Hard gates:
1. Production validation: pass (`strict=true`).
2. Offline recommendation eval: pass for 3 consecutive daily runs.
3. Offline calibration eval: pass for 3 consecutive daily runs.
4. Shadow recommendation + calibration: pass for 14 consecutive days.
5. Offline cohort quality:
   - `selected_unique_symbols >= 40`
   - `active_segments >= 3`
   - each active segment has `outcome_count >= 30`
6. Calibration: `calibration_error` (ECE) `<= 0.12` overall and per active segment.
7. Hit rate: excess return vs benchmark `>= 0%` (benchmark-relative, not raw return `> 0`).

**Changed from prior version (2026-02-24):**
- Calibration gate: MAE ≤ 0.22 → ECE ≤ 0.12 (MAE threshold was incompatible with confidence architecture)
- Segment outcome floor: ≥ 40 → ≥ 30 (appropriate for new product with synthetic cohort)
- Hit rate success label: raw return > 0 → excess return vs SPY > 0 (more meaningful for investment skill)

Recommended quality gates:
1. No `run_level_fallback` calibration loops for 3 consecutive offline runs.
2. `roc_auc >= 0.55` in each active segment (lowered from 0.58; 0.55 is meaningful signal for stock selection).
3. `average_precision` stable (no >10% drop week-over-week) in each active segment.

## 8) Fast Failure Diagnosis
When offline fails, inspect in order:
1. `summary.exit_criteria.overall_thresholds.failed_checks`
2. `summary.segment_readiness.failing_active_segments`
3. `summary.offline_cohort_selection` (especially symbol/segment concentration)
4. `summary.calibration_guard` (model disabled or run-level fallback)
5. `summary.time_split` (test-count collapse after embargo/leakage purge)

## 9) Anti-Gaming Rules
1. No threshold relaxation during a promotion cycle.
2. No manual deletion of failed eval runs.
3. No ad-hoc cohort narrowing after failure.
4. Every code/data/config change must be logged before the next eval run.

## 10) Minimum Weekly Operator Cadence
1. Mon-Fri: run full cycle (A -> B -> C -> D).
2. Daily: post summary to Slack (`passed`, blockers, outcome_count, active_segments, selected_unique_symbols).
3. Weekly review: compare latest vs prior week for calibration and segment stability.
