# Eval Progression Runbook (Prod-Like Expansion)

This runbook expands evals from controlled cohorts to broad realistic cohorts while preserving recommendation quality gates.

## 1) Objective
- Move from curated pass-state to production-like pass-state without relaxing thresholds.
- Keep shadow mode safe: evals run on live data, user-facing recommendations do not change.
- Prevent accidental cherry-picking by requiring fixed cohorts, fixed windows, and audit artifacts.

## 2) Scope and Preconditions
- Region: `us` (repeat per region if needed).
- API and worker deployed.
- Latest migrations applied.
- Phase-1 source freshness and production validation passing.

## 3) Environment
Set once in shell:

```bash
export API_BASE_URL="https://<your-api-host>"
export SERVICE_API_KEY="<service-api-key>"
export REGION="us"
```

## 4) Promotion Tiers

### Tier A: Curated Deterministic Baseline
Use this to verify no regressions after code/data changes.

Recommendation eval:
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/eval/recommendation/run?region=$REGION" \
  -H "X-API-Key: $SERVICE_API_KEY" -H "Content-Type: application/json" \
  -d '{
    "mode":"shadow",
    "max_rows":3000,
    "min_hit_rate":0.52,
    "max_calibration_error":0.22,
    "max_avg_buy_drawdown":0.18,
    "max_turnover_cost_bps":35,
    "min_gate_pass_rate":0.35,
    "required_consecutive_passes":5
  }'
```

Calibration eval:
```bash
curl -s -X POST "$API_BASE_URL/engines/ops/eval/calibration/run?region=$REGION" \
  -H "X-API-Key: $SERVICE_API_KEY" -H "Content-Type: application/json" \
  -d '{
    "mode":"shadow",
    "max_rows":3000,
    "max_calibration_error":0.22,
    "required_consecutive_passes":5
  }'
```

### Tier B: Staged Realistic Expansion
Increase diversity of users, profiles, and time windows.
- Include conservative/moderate/aggressive profiles.
- Include short/medium/long horizons.
- Include tax and liquidity variations.
- Keep thresholds unchanged.

Use same endpoints as Tier A, but run on broader live cohort population and keep `mode:"shadow"`.

### Tier C: Broad Production-Like Shadow
Run daily on broad realistic cohorts from live pipeline.
- Same thresholds.
- Same shadow mode.
- Require rolling stability and consecutive pass gates before promotion.

## 5) Read Results

Recommendation latest:
```bash
curl -s "$API_BASE_URL/engines/ops/eval/recommendation/latest?region=$REGION&mode=shadow" \
  -H "X-API-Key: $SERVICE_API_KEY"
```

Calibration latest:
```bash
curl -s "$API_BASE_URL/engines/ops/eval/calibration/latest?region=$REGION&mode=shadow" \
  -H "X-API-Key: $SERVICE_API_KEY"
```

## 6) Pass/Fail Contract (Do Not Relax)
Recommendation eval must pass:
- Hit-rate floor
- Calibration error cap
- Drawdown cap
- Turnover-cost cap
- Gate pass-rate floor
- Segment gates (active segments)
- Rolling-window stability
- Consecutive pass gate
- Drift controls

Calibration eval must pass:
- Overall calibration error cap
- Segment calibration gates (active segments)
- Rolling-window stability
- Consecutive pass gate
- Drift controls

## 7) Operator Triage When Failing
If recommendation eval fails, check:
1. `summary.exit_criteria` for failing gate names.
2. `summary.gate_reasons` for dominant rejection reasons.
3. Segment breakdown for which profile/horizon is failing.
4. `confidence_model_version` drift and recent model changes.

If calibration fails, check:
1. `summary.overall.calibration_error` and CI high.
2. Segment rows where `gate_sample_status` is `active` but failing.
3. Confidence distribution skew (too many HOLD/high confidence mismatch).

## 8) Anti-Gaming Rules
- No manual deletion of failing eval rows during promotion decisions.
- Do not narrow cohorts ad hoc after a fail without documenting why.
- Keep thresholds and window settings fixed during a promotion cycle.
- Log all code/data/config changes between eval runs.

## 9) Required Artifacts Per Promotion Decision
- Latest recommendation eval JSON.
- Latest calibration eval JSON.
- Last 7-day trend from ops dashboard.
- List of code commits and data/config changes since previous green run.
- Explicit decision: `promote` or `hold`, with blocker list if hold.

## 10) Suggested Cadence
- Daily: shadow evals (automated scheduler).
- Weekly: promotion review against last 7-day stability.
- Release: block release if either eval gate is red.

## 11) Rollback Rule
If a promotion causes gate failure:
1. Freeze rollout.
2. Revert last confidence/scoring/routing change.
3. Re-run Tier A, then Tier B.
4. Resume Tier C only after consecutive pass gate is restored.

