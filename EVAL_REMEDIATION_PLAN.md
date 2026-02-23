# Eval Remediation Execution Plan

## Goal
Pass recommendation and calibration eval gates without relaxing thresholds by fixing first-principles objective/model issues.

## Root Causes (First Principles)
1. Evals were frequently selecting legacy confidence model rows (`legacy_v0`) instead of production deterministic model rows.
2. This caused systematic confidence miscalibration and poor regret metrics despite acceptable directional hit rate.
3. Scheduler shadow eval jobs did not pin model version, so outcomes drifted with whatever model happened to be latest.

## Execution Plan

### Phase 1 (Implemented)
1. Pin default eval model selection to production deterministic model.
   - Files:
     - `services/api/app/engines/eval_recommendation.py`
     - `services/api/app/engines/eval_calibration.py`
   - Behavior:
     - If request does not provide `confidence_model_version`, eval now prefers `EVAL_CONFIDENCE_MODEL_VERSION` (default `deterministic_action_v1`) when data exists.
     - Falls back to latest non-legacy model before legacy.

2. Pin scheduler shadow evals to deterministic model.
   - File:
     - `services/api/app/workers/scheduler.py`
   - Behavior:
     - `eval.recommendation.backtest` and `eval.calibration.run` scheduled jobs pass explicit `confidence_model_version`.

3. Add ops documentation for model pinning.
   - File:
     - `OPS_GUIDE.md`

### Phase 2 (Implemented, prerequisite hardening)
1. Validation and ingestion reliability hardening:
   - Recommendation gate integrity auto-remediation.
   - Phase-1 source freshness transient-error handling.
   - Chunked/capped bulk ingestion writes for heavy sources.

### Phase 3 (Next)
1. Expand active segment coverage beyond one dominant segment.
2. Add explicit economic objective training features (expected utility/regret-aware ranking).
3. Add periodic model-selection audit in ops dashboard (model share by recent recommendations).

## Verification Results

### Production Validation
- Latest strict validation passed (`checks_passed=6/6`, `blockers=0`).

### Shadow Evals (default run path, no manual model override)
- Recommendation eval:
  - `confidence_model_version=deterministic_action_v1`
  - `exit_criteria.passed=true`
- Calibration eval:
  - `confidence_model_version=deterministic_action_v1`
  - `exit_criteria.passed=true`

## Runtime Controls
- Optional env override:
  - `EVAL_CONFIDENCE_MODEL_VERSION=deterministic_action_v1`
- Per-run override still available through eval API request body:
  - `confidence_model_version`

