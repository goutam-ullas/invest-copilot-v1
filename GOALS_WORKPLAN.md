# Onyx Goals and Workplan

Living execution tracker for product goals, evaluation outcomes, and near-term delivery plan.

Last updated: 2026-02-23

## 1. High-Level Product Objective
Build an evidence-first, multi-tenant research factory that feels like a personal institutional buy-side team for each investor.

The product must let a non-expert user do three things clearly and reliably:
1. Set personal investment goals and constraints.
2. Receive stock ideas tailored to those goals with plain-language reasoning and evidence.
3. Give feedback on each idea so the system improves over time.

Definition of success:
1. Recommendations are tailored, explainable, and challengeable.
2. Data quality and freshness are continuously monitored and gated.
3. Historical robustness is proven (not only live shadow performance).
4. The system scales to thousands of users with shared research and user-specific overlays.

## 2. Current Snapshot (as of 2026-02-23)
1. Live shadow evals are passing.
2. Offline historical evals are now passing on the latest build after matured-only cohort selection.
3. Current key gap: robustness is still concentrated in a single dominant segment and needs broader cohort coverage.

Latest evaluation posture:
1. Eval cards pass rate: 4/4 (100%).
2. Shadow recommendation: pass.
3. Shadow calibration: pass.
4. Offline recommendation: pass.
5. Offline calibration: pass.

## 3. Root Causes We Are Solving
1. Too few matured historical outcomes in offline cohorts (low label coverage).
2. Confidence calibration not robust across segments/regimes.
3. Gate policy too restrictive for historical evidence density, producing very low offline gate-pass.
4. Segment imbalance and concentration reduce robustness.
5. Shadow and offline distributions are not aligned enough.

## 4. Big Rocks (Most Likely to Improve Historical Backtests)
1. Label-complete, point-in-time-correct offline outcomes dataset.
2. Segment-balanced cohort construction for offline eval.
3. Hierarchical calibration (global + action + segment fallback).
4. Gate policy split into hard-safety checks and tunable soft-scoring checks.
5. Action diversity and goal-sensitivity safeguards.
6. Leakage/time-integrity checks as hard eval gates.
7. Focused historical backfill for missing evidence/features.

## 5. Two-Week Execution Plan
Target completion window: 2026-02-23 to 2026-03-06

Hard exit criteria:
1. Offline outcome coverage >= 90%.
2. Offline outcome count >= 300.
3. Active segments >= 3, each with >= 40 outcomes.
4. Offline calibration error <= 0.22 overall and <= 0.25 for each active segment.
5. Offline gate pass rate >= 35%.
6. All leakage/time-integrity checks passing.
7. Recommendation and calibration offline evals pass on rolling windows.

### Week 1 (Data and Evaluation Foundation)
| Workstream | Deliverable | Exit signal | Status |
|---|---|---|---|
| Baseline freeze | Snapshot current eval metrics and thresholds in ops views | Baseline vs current comparison visible | Planned |
| PIT outcomes | Materialize matured offline labels only | Offline outcome coverage materially increases | Planned |
| Cohort balancing | Stratified offline cohorts by risk/horizon | >= 3 active segments in dry-runs | Planned |
| Calibration v2 | Time-split hierarchical calibration pipeline | Offline calibration error trend down | Planned |

### Week 2 (Policy Alignment and Hardening)
| Workstream | Deliverable | Exit signal | Status |
|---|---|---|---|
| Gate tuning | Hard-vs-soft gate split with audited tuning | Offline gate pass >= 35% without risk regression | Planned |
| Goal sensitivity | Tests blocking same-picks-across-different-goals behavior | Distinct IPS profiles produce meaningful ranking/action deltas | Planned |
| Leakage gates | Automated leakage/time-integrity checks in eval path | All integrity checks green | Planned |
| Backfill closure | Targeted historical backfills for offline cohort symbols | Required packet coverage >= 95% for eval cohort | Planned |
| Final signoff | 3 consecutive passing offline cycles | Offline recommendation + calibration pass | Planned |

## 6. Running Task Board
Use this section as the day-to-day checklist.

### In Progress
1. [ ] Expand mature offline cohort breadth beyond one dominant segment (risk/horizon diversification).

### Next Up
1. [ ] Increase active offline segments to >= 3 with >= 40 matured outcomes each through targeted backfills.
2. [ ] Tune hard-vs-soft gate split using PIT cohort diagnostics (without relaxing thresholds).
3. [ ] Add leakage integrity checks to fail fast on any time-traveled label joins.

### Done
1. [x] Eval model default pinned to `deterministic_action_v1`.
2. [x] Scheduler shadow eval jobs pinned to deterministic model.
3. [x] Ops dashboard upgraded with model-share and segment-balance diagnostics.
4. [x] Offline eval cohort now uses matured-only candidate selection with configurable larger pool fetch.
5. [x] Offline eval cohort now applies segment-balanced sampling before scoring.
6. [x] Offline eval proxy/synthetic fallback disabled (shadow-only), to keep offline labels strict.
7. [x] Added persistent PIT outcomes schema + materialization engine and wired API/scheduler/worker hooks.
8. [x] Offline eval engines now consume PIT outcomes when available and enforce strict active-segment requirement (no fallback-to-1 behavior).
9. [x] Added baseline-vs-current comparison block to recommendation and calibration eval summaries.

## 7. Decision Log
| Date (UTC) | Decision | Why | Owner |
|---|---|---|---|
| 2026-02-23 | Prioritize offline robustness before broad UI polish | Shadow-only pass is insufficient for historical reliability | Team |
| 2026-02-23 | Keep eval criteria strict | Avoid false confidence from relaxed gates | Team |

## 8. Update Log
Add one entry each time this plan changes.

| Date (UTC) | What changed | Impact |
|---|---|---|
| 2026-02-23 | Initial running goals/workplan created | Shared source of truth for execution and readiness |
| 2026-02-23 | Implemented matured-only + segment-balanced offline cohort selection in eval engines | Improves offline label integrity and reduces recent-recency bias in backtests |
| 2026-02-23 | Deployed cohort-selection changes and re-ran offline evals (recommendation + calibration passed) | Priority-2 eval exit criteria reached on current data, with remaining concentration risk flagged |
| 2026-02-23 | Added PIT outcomes materialization and integrated PIT-first offline labels + strict segment gating + baseline comparison | Tightens time integrity, removes silent segment fallback, and makes regressions visible run-over-run |
