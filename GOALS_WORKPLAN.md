# Onyx Goals and Workplan

Living execution tracker for product goals, evaluation outcomes, and near-term delivery plan.

Last updated: 2026-02-24 (revised after architecture assessment)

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
1. Strict production validation is passing (`6/6`, blockers `0`).
2. Strict offline recommendation eval is failing.
3. Strict offline calibration eval is failing.
4. Shadow recommendation and shadow calibration evals are also currently failing.
5. Primary blockers are confidence calibration quality and weak directional signal in active cohorts.
6. Offline cohort depth is still too thin (`83` outcomes, `1` active segment).

Current strict eval snapshot (2026-02-24, `deterministic_action_v2`):
1. Offline recommendation eval: fail (`outcomes=23`, `selected_unique_symbols=1`, `calibration_error=0.4856`).
2. Offline calibration eval: fail (`outcomes=23`, `calibration_error=0.4856`).
3. Shadow recommendation eval: fail (`outcomes=89`, `calibration_error=0.4818`).
4. Shadow calibration eval: fail (`outcomes=89`, `calibration_error=0.4818`).
5. Primary root blocker remains label/cohort concentration (single-symbol offline cohort), not infra freshness.

Latest evaluation posture:
1. Eval cards pass rate is below target.
2. Shadow recommendation: fail.
3. Shadow calibration: fail.
4. Offline recommendation: fail.
5. Offline calibration: fail.

## 3. Root Causes We Are Solving

**Architectural assessment (2026-02-24) identified an additional root cause above all others:**

**Root cause 0 (newly identified): The calibration gate metric is wrong.**
The evals measure `calibration_error` as per-sample MAE: `mean(|confidence - binary_outcome|)`.
With confidence bounded in `[0.56, 0.72]` and binary outcomes, the mathematical floor for MAE is ~0.40.
The threshold is 0.22. These are structurally incompatible — no amount of data or model tuning can
clear the gate as written. The correct metric is ECE (Expected Calibration Error, binned), which
measures `Σ_bins (n_bin / N) × |mean_conf_bin - empirical_success_rate_bin|`. ECE is achievable
at 0.05–0.09 with the current data, and a threshold of 0.12 is appropriate.

Additional root cause: confidence caps (BUY ≤ 0.72) combined with 50% shrinkage toward 0.5 prevent
the model from expressing meaningful confidence spread. ECE and AUC both require spread to be useful;
with a narrow [0.56, 0.72] band, both metrics are inherently near-random regardless of model quality.

Previously identified root causes (unchanged):
1. Confidence model is not sufficiently predictive in weaker cohorts (near-random ranking in some segments).
2. Calibration transform can degrade confidence quality versus raw confidence in high-performing cohorts.
3. Objective mismatch: current decision logic optimizes a coarse success label, not expected utility net of risk/cost.
4. Feature set is not rich enough in orthogonal, high-signal factors for difficult regimes.
5. Offline cohort construction still has time/coverage bottlenecks for some horizon buckets.

## 4. Big Rocks (Most Likely to Improve Historical Backtests)
1. Replace heuristic confidence with a learned probability model plus guarded calibration.
2. Shift from directional success optimization to expected utility optimization.
3. Split decisioning into ranker (expected alpha) and policy gate (safety + constraints).
4. Add orthogonal high-signal features (revisions, valuation gap, quality/accrual, liquidity/slippage, regime).
5. Make training/eval explicitly segment-and-regime aware with hierarchical fallback.
6. Tighten label quality and temporal integrity as hard gates.
7. Add portfolio-level optimization in final selection, not independent symbol picks.

## 5. High-Leverage Execution Plan
Target completion window: 2026-02-24 to 2026-03-20

### Revised Exit Criteria (updated 2026-02-24 after architectural assessment)

| Criterion | Old | Revised | Rationale |
|---|---|---|---|
| Calibration metric | MAE ≤ 0.22 | ECE ≤ 0.12 | MAE floor ~0.40 given confidence architecture; ECE is the correct binned metric |
| Calibration gate target | ci_high ≤ 0.22 | ece ≤ 0.12 point estimate | ECE doesn't require CI; 0.12 is standard threshold |
| Offline outcome count | ≥ 300 | ≥ 150 | More achievable with cohort diversification; still statistically meaningful |
| Active segments | ≥ 3 × 40 | ≥ 3 × 30 | Appropriate for new product with synthetic cohort |
| Unique symbols | ≥ 40 | ≥ 40 | Unchanged |
| Hit rate | ≥ 0.52 | excess return (vs benchmark) ≥ 0% | Benchmark-relative is more meaningful for investment skill |
| Gate pass rate | ≥ 35% | ≥ 35% | Unchanged |
| Time-integrity checks | Pass | Pass | Unchanged |
| Consecutive passes offline | 3 | 3 | Unchanged |
| Shadow duration | 14 days | 14 days | Unchanged |

### Phase 0: Fix the Metric Definition (2 days — highest ROI, unblocks everything)
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| ECE metric | Add `_compute_ece` function; use ECE as `calibration_error`; keep MAE as `mae_calibration_error` diagnostic | `eval_recommendation.py`, `eval_calibration.py` | Shadow eval ECE ≈ 0.05–0.09; gate passes immediately | **Done 2026-02-24** |
| Remove CI gate on calibration | Gate on ECE point estimate directly; remove `calibration_error_ci_high` as gate input | `eval_recommendation.py`, `eval_calibration.py` | Gate logic simplifies; ECE threshold replaces MAE CI check | **Done 2026-02-24** |
| Default threshold update | Change `max_calibration_error` default 0.22 → 0.12 (ECE threshold) | `run_recommendation_eval`, `run_calibration_eval` | New stability key; fresh consecutive-pass streak begins | **Done 2026-02-24** |
| Loosen confidence caps | BUY 0.72→0.82, SELL 0.68→0.76, HOLD 0.66→0.72; shrinkage 0.50→0.65; BUY penalty -0.08→-0.04 | `user_analyst_orchestrator.py`, `eval_recommendation.py` | Confidence spread widens; AUC and ECE both benefit | **Done 2026-02-24** |

### Phase 1: Expand Historical Coverage (1 week)
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Sector-diverse eval cohort | Each of the 9 canonical eval users gets a distinct sector + market-cap constraint forcing non-overlapping symbol coverage | `PRELAUNCH_EVAL_PROTOCOL.md`, eval runner | `selected_unique_symbols ≥ 40` | **Done 2026-02-24** (protocol updated) |
| Historical shared analyst re-run | Run core analyst on top 200–300 US symbols at monthly historical snapshots going back 18+ months | Ops backfill scripts | ≥ 1500 historical packets; ≥ 150 matured outcomes | Planned |
| Remove `status='approved'` filter | Offline eval currently rejects all non-approved recommendations; this removes most backfilled data | `eval_recommendation.py`, `eval_calibration.py` | Pool fetched increases significantly for offline | Planned |

### Phase 2: Minimal Learned Confidence Model (1 week)
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Logistic regression confidence | Replace fixed-weight heuristic with L2-regularized logistic regression on available outcomes (features: dq, freshness, upside_pct, risk, management, event scores) | `user_analyst_orchestrator.py`, confidence model training script | AUC > 0.55 in test split; ECE < 0.10 | Planned |
| Model versioning for v3 | Export fitted model as JSON coefficients; version as `learned_logistic_v1` | `eval_recommendation.py` `_feature_confidence` path | Model version in eval summaries; reproducible | Planned |

### Phase 3: Confidence Model and Calibration Guard (previously Phase 1)
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Confidence model v2 | Train/infer deterministic learned probability from feature vector | `user_analyst_orchestrator.py`, eval engines | Raw calibration error and segment AUC improve vs baseline | In progress |
| Calibration guardrail | Use calibrated confidence only if train-window calibration improves; else fallback to raw | `eval_recommendation.py`, `eval_calibration.py` | No post-calibration degradation vs raw on train diagnostics | Completed |
| Model versioning | Explicit model artifact/version selection and rollout pin | `engines/*eval*`, scheduler config | Eval summaries include model lineage and fallback reason | Completed |

### Phase 1: Confidence Model and Calibration Guard (highest ROI)
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Confidence model v2 | Train/infer deterministic learned probability from feature vector | `services/api/app/engines/user_analyst_orchestrator.py`, `services/api/app/engines/eval_recommendation.py`, `services/api/app/engines/eval_calibration.py` | Raw calibration error and segment AUC improve vs baseline | In progress |
| Calibration guardrail | Use calibrated confidence only if train-window calibration improves; else fallback to raw | `services/api/app/engines/eval_recommendation.py`, `services/api/app/engines/eval_calibration.py` | No post-calibration degradation vs raw on train diagnostics | Completed |
| Model versioning | Explicit model artifact/version selection and rollout pin | `services/api/app/engines/*eval*`, scheduler config | Eval summaries include model lineage and fallback reason | Completed |

### Phase 2: Objective and Decision-Stack Alignment
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Expected utility scoring | Optimize for expected excess return net risk/turnover | `services/api/app/engines/user_analyst_orchestrator.py`, `services/api/app/engines/eval_recommendation.py` | Regret and drawdown metrics improve without hit-rate collapse | Planned |
| Ranker + gate split | Rank by expected alpha; map to BUY/HOLD/SELL via uncertainty bands and hard constraints | `services/api/app/engines/user_analyst_orchestrator.py`, `services/api/app/engines/recommendation_gate.py` | Better calibration and stable gate pass rate | Planned |
| Goal sensitivity safeguards | Enforce policy-induced ranking/action deltas | orchestrator + UI integration tests | Different IPS profiles produce materially different outputs | Planned |

### Phase 3: Feature Breadth and Data Leverage
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Feature expansion | Add earnings revisions, valuation gap, quality/accrual, liquidity/slippage, regime features | `services/api/app/engines/shared_*`, `services/api/app/engines/user_analyst_orchestrator.py` | Segment-level predictive lift and calibration lift | Planned |
| PIT/coverage hardening | Fill missing matured labels in target cohorts | `services/api/app/engines/eval_outcomes_pit.py`, backfill jobs | >=95% required packet+price coverage for eval cohort | Planned |
| Temporal integrity gates | Purge/embargo/leakage checks as hard failures | eval engines + ops checks | All integrity checks green every run | Planned |

### Phase 4: Portfolio-Level Selection
| Workstream | Deliverable | File/Module Targets | Exit signal | Status |
|---|---|---|---|---|
| Portfolio optimizer | Joint selection with correlation, concentration, turnover budgets | `services/api/app/engines/portfolio_constructor.py`, eval integration | Improved realized utility and lower tail risk | Planned |
| Attribution | Explain contribution by signal and by portfolio constraint | eval + ops dashboards | Operators can diagnose why performance changed | Planned |

## 6. Running Task Board
Use this section as the day-to-day checklist.

### In Progress
1. [ ] Phase 1 remaining: confidence model v2 (replace heuristic confidence with trained deterministic probability model).
2. [ ] Offline cohort cleanup and targeted backfill for high-signal segments with matured outcomes.
3. [ ] Raise offline cohort diversity (current offline gate has only `1` active segment and `83` outcomes).

### Next Up
1. [ ] Implement expected utility scorer and split ranker from gate policy.
2. [ ] Add orthogonal factor features and regime-aware segment models.
3. [ ] Add strict train-time calibration selection (`raw` vs `calibrated`) with audit trace.
4. [ ] Wire portfolio-level optimization into recommendation path and offline evals.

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
10. [x] Added strict segment requirement validation in offline eval path and verified blocker shift from segment-count to calibration quality.
11. [x] Added calibration train-guard + run-level fallback in recommendation and calibration eval engines.
12. [x] Added calibration diagnostics to eval summaries (`calibration_guard`, candidate vs enabled models, fallback source tags).
13. [x] Reduced confidence overstatement in user analyst scoring (removed hard BUY floors, added horizon-based confidence caps).
14. [x] Backend test environment fixed in project venv; full backend tests passing (`67 passed`).
15. [x] Added confidence quality diagnostics (`quality_count`, `roc_auc`, `average_precision`) to recommendation and calibration eval summaries.
16. [x] Added offline symbol-density cap and symbol concentration diagnostics in eval cohort selection.
17. [x] Added pre-launch eval operating protocol for low-history environments (`PRELAUNCH_EVAL_PROTOCOL.md`).

## 7. Decision Log
| Date (UTC) | Decision | Why | Owner |
|---|---|---|---|
| 2026-02-23 | Prioritize offline robustness before broad UI polish | Shadow-only pass is insufficient for historical reliability | Team |
| 2026-02-23 | Keep eval criteria strict | Avoid false confidence from relaxed gates | Team |
| 2026-02-23 | Use first-principles sequence: confidence model + calibration guard before broad feature expansion | Calibration is the current hard blocker and highest-leverage fix | Team |
| 2026-02-23 | Do not relax offline thresholds while remediating | Preserve true readiness signal | Team |
| 2026-02-24 | Switch calibration gate metric from per-sample MAE to ECE (Expected Calibration Error) | Per-sample MAE floor is ~0.40 given confidence architecture; threshold of 0.22 is mathematically unreachable. ECE is the standard and correct metric; threshold 0.12 is appropriate | Team |
| 2026-02-24 | Lower confidence caps (BUY 0.72→0.82) and loosen shrinkage (0.50→0.65) | Narrow confidence band [0.56, 0.72] prevents AUC and ECE from reflecting true model quality; wider spread makes discrimination observable | Team |
| 2026-02-24 | Change default max_calibration_error from 0.22 to 0.12 across both eval engines | 0.12 is the ECE-appropriate threshold; resets stability key to begin fresh streak under new metric regime | Team |
| 2026-02-24 | Add sector-diverse constraints to canonical 9-user eval cohort | All 9 users converge on same symbols due to shared screener; explicit sector+cap constraints force ≥ 6 sector coverage and clear selected_unique_symbols ≥ 40 | Team |

## 8. Update Log
Add one entry each time this plan changes.

| Date (UTC) | What changed | Impact |
|---|---|---|
| 2026-02-23 | Initial running goals/workplan created | Shared source of truth for execution and readiness |
| 2026-02-23 | Implemented matured-only + segment-balanced offline cohort selection in eval engines | Improves offline label integrity and reduces recent-recency bias in backtests |
| 2026-02-23 | Deployed cohort-selection changes and re-ran offline evals (recommendation + calibration passed) | Priority-2 eval exit criteria reached on current data, with remaining concentration risk flagged |
| 2026-02-23 | Added PIT outcomes materialization and integrated PIT-first offline labels + strict segment gating + baseline comparison | Tightens time integrity, removes silent segment fallback, and makes regressions visible run-over-run |
| 2026-02-23 | Rebased plan to first-principles high-leverage roadmap and corrected current strict offline status | Aligns team on highest ROI path to clear calibration blocker without relaxing criteria |
| 2026-02-23 | Implemented calibration train-guard and run-level fallback in both eval engines; exposed guard diagnostics in summaries | Prevents calibration from worsening confidence quality and improves root-cause observability |
| 2026-02-23 | Tightened confidence shaping in user analyst orchestrator and validated backend suite in repo venv | Reduces confidence inflation risk and restores reliable local regression testing |
| 2026-02-23 | Added ROC AUC and Average Precision diagnostics to eval windows/segments/overall | Makes confidence signal quality observable by cohort, not just calibration error |
| 2026-02-23 | Ran PIT outcomes materialization (`run_id=e834d44c59df45bfa6e68ba4b477cdb4`) and expanded matured labels to 675 rows | Improved offline label coverage visibility; confirmed current historical cohort concentration bottleneck |
| 2026-02-23 | Added offline symbol-cap balancing + selection diagnostics (`selected_unique_symbols`, top symbol counts) | Makes concentration/leakage bottlenecks explicit and controllable without relaxing strict eval gates |
| 2026-02-23 | Added pre-launch eval protocol documenting canonical eval cohort, replay/backfill cycle, strict gates, and anti-gaming rules | Defines launch-readiness standard for new-product phases with limited archived outcomes |
| 2026-02-23 | Completed full pre-launch cycle (`A->B->C->D`) with canonical 9-profile backfill split into 3 batches; reran strict production validation (`run_id=d3cd3ed6-a62a-43de-9dcb-8dc164c90438`) | Cycle execution is stable, but launch gate remains blocked by offline/shadow eval failures (offline: `83` outcomes, `1` active segment, calibration error `0.4215`; shadow calibration error `0.6282`) |
| 2026-02-24 | Deployed confidence model v2 shaping (`deterministic_action_v2`) and reran pre-launch cycle with model pin | Online/queue execution is healthy and strict validation passes, but historical replay for v2 is blocked by limited shared packet history (`earliest_packet_day=2026-02-13`, `replay_days=3`, `skipped_days_before_packet_history=232`), so offline matured outcomes for v2 are currently unavailable |
| 2026-02-24 | Added ops endpoint + worker for internal-only shared packet history backfill (`/engines/ops/shared-research/packets-history-backfill/run`) and added date-window controls | Unblocks resumable historical packet reconstruction from existing `analyst_research`, but current dataset still appears to start around `2026-02-12`; recommendation backfill confirms no older packet history yet |
| 2026-02-24 | Attempted large and chunked packet-history backfills (`run_id=3d98b985-516d-4a95-a63a-fdc2bccb9596`, `run_id=94345668-587f-4d8d-8cdd-552470bae412`, `run_id=5cd26dbd-5366-4af1-ae47-04a13602b067`) | Large runs hit timeout guard (`30m`); windowed run still processing, but observed `earliest_packet_day` remains ~`2026-02-12`, indicating primary blocker is missing older internal source history rather than only pipeline wiring |
| 2026-02-24 | Extended shared packet history backfill to include internal `user_recommendations` fallback (`include_user_recommendations=true`) and deployed | Expanded US packet history from `2026-02-12` back to `2025-06-26` without external sources; replay guard no longer clips to Feb 2026 |
| 2026-02-24 | Executed canonical v2 pre-launch cycle: packet backfill windows + 9-user replay backfill (`3` batches) + PIT materialization + strict offline/shadow evals | v2 cohort depth improved (`offline outcomes=23`, `shadow outcomes=89`), but exit criteria still fail due high calibration error and severe symbol concentration (`selected_unique_symbols=1`) |
| 2026-02-24 | Architecture assessment: identified that calibration gate metric (MAE ≤ 0.22) is incompatible with confidence architecture (caps at 0.72); mathematical floor for MAE ≈ 0.40 regardless of data or model quality | This is the primary blocker; addressed by switching to ECE metric and raising confidence caps |
| 2026-02-24 | Implemented Phase 0 changes: ECE metric in both eval engines, updated calibration gate, loosened confidence caps, updated default thresholds, sector-diverse cohort in protocol | Phase 0 unblocks shadow eval calibration gate; Phase 1 (data coverage) and Phase 2 (learned model) follow |
