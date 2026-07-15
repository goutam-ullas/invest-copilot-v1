# Spec: Top-Percentile Fundamental Forecasting at the 180–365d Horizon

## STATUS (2026-07-05) — the operating loop
**Direction (founder-set 2026-07-05):** iterate `build → backtest → update-this-plan` in a
tight loop; get the **deterministic backbone** to top-percentile in **walk-forward backtests
first**, THEN add the LLM layer (more seats, better reasoning), continuing to backtest — do NOT
idle waiting for forward results before the engine is backtest-robust. This REFINES §5/§7's
earlier "forward ledger is the *sole* arbiter": a leak-controlled, multi-regime, **walk-forward**
backtest is now a legitimate *development* arbiter (the forward ledger remains the final
un-gameable arbiter for any *public claim*). See §5.5 for the loop + the anti-overfit protocol
that makes this safe.

**Strategic reset (2026-07-13):** do **not** conclude from the current V2
price-bridge failure that Dawo cannot beat sell-side on price targets. That
would be the wrong inference. The correct read is narrower: the current V2
bridge is structurally weak because it uses an immature assumption→valuation
translation and older/limited analyst seats. The mission remains to beat
sell-side analysts on **price-target accuracy, calibrated distributions, and
security selection**. The strategy is: (a) build Street-grade deterministic
valuation engines, and improve them where possible; (b) use the best
anchor-valid/latest production LLM analyst pods to author better-than-Street
assumptions, not raw price guesses; (c) convert those assumptions through
deterministic valuation kernels; and (d) calibrate every model with rigorous PIT
scorecards versus sell-side target spreads and individual analyst panels. The
rank-overlay results are a valuable early signal, not a retreat from price.

**Built so far (deterministic backbone):**
- Leak-controlled PIT harness (vintage consensus, as-of cohorts/beta/rates, `run_engine_pit`) —
  leakage 0.64 → ~0.25-0.31, residuals named. Multi-regime anchor grid 2021-2025 runs clean.
- Deep history: sector ETFs backfilled to 1998 (`backfill_sector_etf_deep.py`); consensus/earnings
  vintages ~32q (`backfill_estimate_vintages.py`).
- **Factor #1 — macro-regime conditioner** (`regime_conditioner.py`, ship-dark): market temperature
  (v2 extension-gate) × name froth-scale (v3), countercyclical ERP. Mechanism-validated, unit/sign
  bugs caught + fixed on backtest.
- **Factor #2 — sector-cycle conditioner** (`sector_conditioner.py` + `sector_taxonomy.py`,
  ship-dark): 3-layer stack (market → sector → name); CROSS-SECTIONAL extension + regime-forward
  (now on deep 1998+ base rates) + live-only industry overlay. Mechanism-validated.
- Weights on all factors are FROZEN pending walk-forward scoring — NOT hand-tuned on the grid.

**Walk-forward harness — BUILT (2026-07-05, `app/evals/backtest_scoring.py` + `walk_forward.py` +
`scripts/run_walk_forward.py`, adversarially verified, 32 scoring tests).** CRPS/pinball/coverage/
interval-score/dir/bias, train/test date split, as-of baselines (naive/momentum/consensus/analyst).
**FIRST OUT-OF-SAMPLE READ (bare spine, conditioners OFF; 30 large caps × 12 anchors 2013-2024, split
2019, 230 records / 128 not-invertible):** TEST fold CRPS 61.9, coverage 89.3%, dir 62.3% (> momentum
56.2%), **BIAS +46pp** (train +65pp). → the deterministic backbone is **systematically TOO BULLISH**
(implied returns ~46pp above realized — confirms the clean-grid "spine is bullish" finding), **not yet
top-percentile** (|bias| ≫ the 5pp bar; CRPS ~2× worse out-of-sample). Coverage a touch wide. This is
the #1 calibration problem for the factor layer to fix — but do NOT tune the reversion weight on this
report (the harness prints a degrees-of-freedom caution to that effect).
**Two harness limitations surfaced (follow-ups):** (1) consensus + analyst-panel baselines returned
**n=0** — no historical analyst-target vintages exist (`sell_side_ratings.run_ts` doesn't reach back),
so "top-percentile vs analysts" is **only measurable forward** (or needs sourced historical targets);
(2) momentum/consensus baselines are POINT forecasts → no CRPS, so the pre-registered "engine CRPS ≤
momentum CRPS" is unmeasurable as-built — baselines need distributions (momentum + historical-vol band).

**PAIRED FACTOR A/B — DONE (2026-07-05, `--ab` mode, live-default weights, 230 pairs, split 2019).**
The real falsification: does Factor #1+#2 ON beat OFF on the SAME held-out records?
- **TEST fold (n=122):** ΔCRPS(on−off) **−1.01** (63.3→62.3, ~1.6% better), Δ|bias| **−1.2pp** (56.9→55.0),
  coverage/dir unchanged; sign 58 better / 46 worse / 18 equal → z≈1.2, **NOT significant** (p≈0.12).
- **TRAIN fold (n=108):** ΔCRPS −0.57, Δ|bias| −2.6pp; sign 50/17/41 → z≈4.0, strongly significant.
- **Verdict:** passes the pre-registered bar (ΔCRPS<0 + sign majority, both folds) but BY A WHISKER
  out-of-sample. Honest read: the conditioners **DO NO HARM** out-of-sample (no overfit degradation —
  the key negative result → safe to keep ship-dark + accrue forward) and help *consistently in-sample*,
  but the *held-out* effect is **small and not statistically significant** at live defaults (K=200,
  w_sector=0.5). K/weights ARE legitimately tunable — but via the proper split protocol (§5.5), NOT by
  eyeballing this already-observed test fold; and after the calibration layer is made PIT (else we tune
  to the residual leak). So the tuning is deferred to the harness upgrade, not frozen forever.
- **THE HEADLINE PROBLEM IS UNTOUCHED:** the +57pp bullish bias barely moved (−1.2pp). The conditioners
  adjust the DISCOUNT-RATE tilt (ERP) across regime/sector/name; the bias lives in the CENTER of the
  distribution (inversion anchor + reversion strength). So the next factor must target the center.

**(A) Tuning protocol — BUILT (2026-07-05, `run_walk_forward_tune`, 3-way split train<2017/val 2017-20/
test 2020+, adversarially verified, selection uses VALIDATION only). FIRST TUNE (reversion weight
sweep {0,0.15,0.35,0.5,0.7,0.9}, 30 caps × 12 anchors) — a NULL + a REFRAME:**
- Validation CRPS is nearly FLAT (43.61 @0.35 → 44.82 @0.9); tuner SELECTED the DEFAULT 0.35 (no
  improvement); high reversion (0.7-0.9) clearly worse. → **tuning the reversion weight is a DEAD END
  for calibration.** (Honest null — the protocol's first job well done; don't chase this lever.)
- **WHY (the reframe, empirically confirmed):** the +55pp bias is NOT tunable miscalibration — it is the
  **FAIR-VALUE-vs-RETURN-FORECAST mismatch** the founder flagged. The engine emits a FAIR VALUE
  (intrinsic worth ~+70% above spot on avg) and we score it as a 365d RETURN forecast; a fair-value
  model shows persistent unrealized upside, and the reversion weight reverts the DRIVERS not the
  price→fair-value gap, so it can't touch it. SMOKING GUN: the naive **momentum+vol distribution
  baseline BEATS the engine on test CRPS (43.7 vs 66.4)** — because momentum is centered like a return
  (spot×trailing) while the engine centers on fair value. But momentum has terrible coverage (50%) +
  direction (39%) vs the engine's 93%/52% → it's not "momentum wins," it's "the engine's CENTER is
  miscalibrated as a return forecast while its dispersion/direction are OK."
- **THE FIX — BUILT + VALIDATED OUT-OF-SAMPLE (2026-07-05): the FAIR-VALUE → EXPECTED-RETURN
  CONVERGENCE transform** (`backtest_scoring.converge_quantiles`, harness-side, ENGINE UNTOUCHED —
  git-confirmed; re-centers the distribution to median=spot·(1+κ·gap), width preserved). κ sweep
  {0.1..1.0}, 3-way split, validation-selected → **κ=0.1**; CONFIRMED on the held-out TEST fold:
  **CRPS 66.4 → 37.3 (~halved), bias +55pp → −7pp (KILLED), coverage 93%, dir 52%.** Beats the
  momentum-dist baseline on ALL axes (CRPS 37.3 vs 43.7, coverage 93% vs 50%, dir 52% vs 39%) — so the
  engine's distributional machinery was GOOD; it just output a VALUATION not a RETURN forecast, and one
  linear re-centering fixes it. Passes the pre-registered bar decisively (selected-on-validation,
  beats κ=1 identity on test). **THE MEANING: the engine, re-centered, is now a return forecaster that
  beats the naive baseline out-of-sample — a milestone.** EXTENDED κ GRID {0..0.3} (2026-07-05): val-CRPS is now an INTERIOR minimum at **κ≈0.05** (val 18.46;
κ=0 is 18.80, κ=0.1 is 18.68 — a very shallow bowl), test CRPS ~37 flat across κ∈[0,0.1]. **THE
FINDING (important + humbling): the raw valuation gap has ~NO unconditional 365d return-predictive
power** — the CRPS-optimal center is ~95% of the way to spot (κ*≈0.05 ≈ "assume no price move, tiny
valuation tilt"). This matches the efficient-market prior that "cheap by DCF" alone doesn't forecast
1y returns. TENSION: CRPS-opt κ≈0.05 (bias −10pp) vs BIAS-ZERO κ≈0.2 (bias(κ) is linear:
≈68.9·κ−13.9, mean gap ~+69%, mean realized ~+14%) — driven by the TOO-WIDE width (coverage 92% vs 80%
nominal makes CRPS center-insensitive + median-fitting under right-skew). **STRATEGIC IMPLICATION: the
edge is NOT the raw gap — it must come from FACTOR-CONDITIONING κ** (a name that is cheap AND has a
catalyst / accelerating revisions / forward-demand should converge; a name that is merely cheap does
not). Unconditional convergence ≈ 0 (confirmed); conditional convergence > 0 is the top-percentile
thesis to test next. NEXT LEVERS (not more κ tuning): (a) narrow the width to ~80% coverage
(return-vol-based) then re-tune κ — the wide band is why κ* is pinned near 0; (b) **FACTOR-CONDITIONED
κ = κ(forward signals)** — the real NVDA-fix and the actual edge; (c) wiring live = a product decision
(expected-1y-price vs fair value). Still-pending: make the interval-calibration layer PIT; grow n.

**FACTOR-CONDITIONING TEST #1 (momentum) — RUN 2026-07-06, a NULL + a positive CORRECTION.** Regression
(engine untouched, center-only MSE, fit on train<2020, confirm on test≥2020, n_tr=129/n_te=102):
Model A `realized=κ·gap` vs Model B `realized=κ₀·gap+κ₁·(gap·mom_z)`. Train looked supportive (corr
gap·realized +0.17, (gap·mom)·realized +0.21, κ₁=+0.042 right sign). But OUT-OF-SAMPLE:
- **A (unconditional gap) WINS: test MSE 0.709 < B's 0.732 < baseline(center=spot) 0.761.** Momentum-
  conditioning OVERFIT (better in-sample, worse OOS); momentum-alone (0.763) ≈ baseline (no help).
- **POSITIVE CORRECTION to the earlier "gap has ~no predictive power":** the CLEAN center-only MSE
  regression shows the raw gap DOES carry MODEST real OOS skill — κ≈0.12 (MSE-optimal), beating
  center-on-spot by ~7% MSE. The CRPS sweep's κ*≈0.05 was DEPRESSED by the too-wide band (CRPS
  center-insensitive); the center-only regression is the truer read → **κ ≈ 0.10-0.12 is the robust,
  validated unconditional center model.**
- **The conditioning thesis is NOT confirmed by the cleanest available signal (price momentum) at this
  n.** Lesson: at n~130 a 2-param conditioned model already overfits (no regularization) → to test
  conditioning fairly needs (i) more data (grow universe×anchors to hundreds-thousands of records),
  (ii) ridge/regularization, (iii) ideally FUNDAMENTAL signals (earnings-surprise momentum from the
  PIT-clean `earnings_actuals.surprise_dir` vintages; revision-momentum + forward-demand need
  historical vintages we lack). NOT dead — under-powered + wrong-signal. Revised sequence: SHIP the
  unconditional κ≈0.10-0.12 center (validated) → grow n → re-test conditioning with regularization +
  fundamental signals.

**CONDITIONING TEST #2 — the FAIR, WELL-POWERED test (2026-07-06): a decisive NULL + a pivotal RANK
finding.** Cache `xe_backtest_features` (1223 records, ~9.5× test #1; run-once, engine untouched),
ridge (val-selected α), 3-way split (train 454 / val 304 / test 465), rank-IC added. Signals: price
momentum + PIT-clean earnings-surprise momentum. RESULT: **NO conditioned model beats the unconditional
gap model A on BOTH test MSE and rank-IC.** B(price_mom) worse MSE; B(earn_surprise) worse MSE;
B(both) marginal MSE win (−0.005) but LOSES rank-IC (−0.043). Interaction coefs right-sign but tiny +
unstable (they fight when combined). **So conditioning does NOT recover predictive power — a
well-powered null, not the under-powered ambiguity of test #1.**
**THE PIVOTAL FINDING (rank-IC): the gap has MODEST MSE/LEVEL value (A beats center-on-spot 0.459 vs
0.481, gap coef +0.098) but ~ZERO RANK skill — test rank-IC ≈ −0.02 (within ±1 SE of 0 at n=465, NOT
significantly ≠ 0).** I.e. the valuation gap helps the AVERAGE return LEVEL (a calibration/level effect)
but does NOT rank which stocks out/under-perform. For a stock-SELECTION product, rank skill is what
matters — and the deterministic spine has none at 1y. This is a well-evidenced, sobering, strategy-
shaping result: **the deterministic backbone delivers CALIBRATION (killed bias, good coverage, honest
distributions) but NOT stock-RANKING at the 1y horizon.** STRATEGIC IMPLICATIONS: (1) it REINFORCES
the product positioning — calibrated conviction on holdings, NOT a winner-picker / index-beater (the
evidence says the ranker isn't there, so don't build/claim it); (2) it re-motivates the LLM layer with
a SHARP hypothesis — the spine gives calibration but no rank; the LLM seats' potential value is exactly
the qualitative CATALYST reasoning that MIGHT rank (testable via cutoff-matched models = Stage II);
(3) fundamental 1y ranking may be genuinely hard (efficient markets) — honest humility is the default.
CAVEATS: 1y horizon, US large-cap, momentum+earnings-surprise only (revision/demand need vintages we
lack); rank-IC≈0 is NO skill, not anti-skill.

**LLM RANK-PROXY BRIDGE SPOT-CHECK — DONE (2026-07-10, cached E1.1 grid, ZERO new
LLM calls): a real rank signal, but only as a rank overlay, not yet as a priced
distribution author.** On six anchors 2019-2024 (490 cells, 180d+365d replay),
the experimental single `iter_analyst` contract's raw price-blind notch sum
(`analyst_proxy`) produced positive pooled rank-IC: **180d ≈0.259**, **365d
≈0.253**. The optimized bridge leaned overwhelmingly on raw proxy; the priced
`delta_final` channel was weaker, meaning the current kernel bridge is washing out
some LLM ranking information. Leave-one-anchor-out confirmed the direction but
shrunk the composite: **180d LOO ≈0.240-0.273** depending fixed vs selected bridge,
**365d LOO ≈0.251**. Verdict: the LLM analyst is useful as a **price-blind rank
signal**, not yet as a calibrated distribution author. Keep `delta_final` out of
the vote until the bridge is repaired.

**2022 FAILURE DIAGNOSIS + REGIME-GATED PROXY — DONE (2026-07-10): the bad anchor
is a macro/duration shock, not an LLM-only bug.** In 2022 the LLM proxy and the
existing notch probability channel both inverted: high-scored long-duration
growth/semis/software (AMD/NVDA/MU/CRM/AMAT/AMZN) fell hard while low-scored
energy/defensive names (COP/XOM/BMY/ELV/GILD/PEP) held up or rallied. A narrow
PIT regime gate using the existing `regime_conditioner` plus coarse sector
duration / inflation-beneficiary exposure improved the cached score:
conservative fixed gate (`haircut=0.50`, `rescue=0.25`, `tilt=1.00`) moved
180d rank-IC **0.259→0.279** and 365d **0.253→0.274**, while reducing 2022 from
**−0.162→−0.015** at 180d and **−0.238→−0.054** at 365d. An aggressive tuned gate
looked excellent in-sample (**~0.323/0.328 pooled**) but is treated as overfit
until broader anchors exist. Implementation status: `llm_rank_overlay.py` is a
**ship-dark, journalable eval overlay** only; it does NOT alter published
forecasts. Architecture decision: do NOT grow a separate macro brain now. The
generalized regime intelligence belongs in the future shared research substrate
(macro/regime channels → segment/industry exposure join → overlay actions such
as haircut/rescue/widen/confidence-cap). The current fixed gate is evidence and a
requirement for that substrate, not a standalone production policy.

**BROADER 9-ANCHOR CONFIRM + PRODUCT-SHAPED OVERLAY TEST — DONE (2026-07-10):
the robust survivor is raw analyst_proxy; sector-level regime gating is too
blunt.** We paid for only missing cells: added anchors **2017-01-03,
2018-01-02, 2025-01-02** over the 96-symbol E1.1 cache universe; collect result
`n_cells=288`, `contexts_built=254`, `analyst_collected=254`,
`non_invertible=34`, `transient_failures=0`, `llm_calls=254`; 180d realized
backfill complete. Expanded scoring = **744 cells across 9 anchors**. Raw
`analyst_proxy` remains positive and sign-stable, but weaker than the 6-anchor
read: **180d rank-IC 0.222 / sector-neutral 0.186, sign 8/9 positive and
sector-neutral 9/9**; **365d rank-IC 0.197 / sector-neutral 0.170, sign 7/9**.
The conservative fixed gate still improves pooled rank-IC slightly (**180d
0.222→0.231; 365d 0.197→0.206**) and still rescues 2022 (**180d
−0.162→−0.015; 365d −0.238→−0.054**), but it hurts the added anchors
(2017: 180d 0.192→0.174, 365d 0.188→0.164; 2018: 180d 0.164→0.150, 365d
−0.103→−0.124; 2025: 180d 0.087→0.082, 365d 0.170→0.168). LOO gate is worse
than raw (**180d 0.214; 365d 0.178**). **Conclusion: do NOT advance the fixed
sector-level regime gate to product wiring.** Keep `llm_rank_overlay.py`
ship-dark as an eval artifact; generalized regime intelligence waits for the
shared research substrate with name/segment-level exposures.

Product-shaped overlay test (top quintile vs bottom quintile, plus
sector-neutral buckets) on the same 9-anchor grid confirms the rank signal is
economically shaped enough to journal, but not to price:

| Horizon | Signal | Rank-IC | Sector-neutral IC | Top-bottom spread | Top vs universe | Sector-neutral spread | Sign read |
|---|---:|---:|---:|---:|---:|---:|---|
| 180d | `analyst_proxy` | 0.222 | 0.186 | +16.7pp | +10.8pp | +12.5pp | spread 8/9, SN spread 9/9 |
| 180d | `analyst_p_exceed` | 0.206 | 0.178 | +15.2pp | +10.2pp | +11.4pp | spread 8/9, SN spread 9/9 |
| 180d | `notch_p_exceed` | 0.258 | 0.217 | +21.8pp | +12.6pp | +18.5pp | 6-anchor comparator only |
| 180d | `analyst_delta_final` | 0.102 | 0.121 | +8.4pp | +4.7pp | +9.4pp | weak |
| 365d | `analyst_proxy` | 0.197 | 0.170 | +28.6pp | +19.3pp | +26.9pp | spread 7/9 |
| 365d | `analyst_p_exceed` | 0.197 | 0.182 | +31.0pp | +20.7pp | +24.1pp | SN spread 8/9 |
| 365d | `notch_p_exceed` | 0.260 | 0.232 | +40.0pp | +26.5pp | +37.1pp | 6-anchor comparator only |
| 365d | `analyst_delta_final` | 0.068 | 0.077 | +11.7pp | +6.8pp | +16.6pp | fails sign test |

Operational conclusion frozen: **journal raw `analyst_proxy` ship-dark as a
rank/conviction overlay; do not alter fair-value centers or `p_beat_sector_pct`;
keep `notch_p_exceed` as the stronger incumbent comparator where available; keep
`analyst_delta_final` out until the assumption→kernel bridge is repaired.** The
next engineering step is overlay journaling (`analyst_proxy_rank_overlay:v1`)
with raw signal, rank percentile, sector percentile, horizon, contract hash, and
provenance, so forward/live evidence starts accruing while V3 A1/A2 is tested
separately.

**Overlay journaling implementation — DONE (2026-07-10).**
`llm_rank_overlay.py` now exposes idempotent forecast-ledger helpers for
`object_type='rank_overlay'` under model version
`analyst_proxy_rank_overlay:v1`; payloads are explicitly `ship_dark=true` and
`does_not_affect_price=true`. `journal_analyst_proxy_overlay.py` backfills cached
`xe_iter_analyst.proxy_scalar` rows into `forecast_ledger` without new LLM calls.
Fly prod backfill on app `api-morning-silence-6501` / worker `2879694c1d9348`
completed cleanly for contract
`fc3a012a8470fd1dcd30885ac8b21573fb26af66a47485bf8d5a8a594c5429b7`: dry-run
loaded **744** cells and wrote-shape **1,488** horizon rows; write inserted
**1,488** rows with zero skips. Independent ledger verification: **744 rows @
180d** and **744 rows @ 365d**, run_ts range **2017-01-03 → 2025-01-02**. Sample
payload includes raw signal, cross-sectional rank percentile, sector percentile,
sector, horizon, source contract hash, source anchor, and provenance. This closes
Stage IIa step 2 for the historical E1.1 grid; live V3 wiring still waits for the
real A1/A2 analyst-seat output source.

**V3 A1/A2 small-grid pod comparator — IN PROGRESS (2026-07-10).**
Step 3 implementation added `collect-analyst-pod` to `rank_ic_iterate.py` under
fixed hash `analyst_pod_v3_a2d9527cbb48de3ecca4663b561be009`, caching the whole
`analyst_seat_v3.run_analyst_pod` result per cell so `kernel_confirm` can replay
it with zero new LLM calls. `kernel_confirm.py` now distinguishes generic
multi-seat cached rows from the fixed production notch-layer hash, allowing
`include_notch=True` to compare **spine vs notch vs V3 pod** on the same cells.
Target small grid: 30 symbols
(`AAPL, AMAT, AMD, AMZN, AVGO, CAT, COP, COST, CRM, CVX, DE, DIS, GOOGL, HD,
INTC, JNJ, LLY, META, MRK, MSFT, MU, NFLX, NVDA, NOW, OXY, PEP, PFE, PG, UNH,
XOM`) × anchors `2021-01-04, 2022-01-03, 2023-01-03` = **90 cells**, all with
existing baseline+notch comparator coverage and including the 2022 failure
regime. Dry-run verified `contexts_reused=90`, `contexts_built=0`,
`non_invertible=0`; the stub rows were deleted before paid launch. Real detached
worker run launched on Fly app `api-morning-silence-6501`, worker
`2879694c1d9348`; artifacts:
`/tmp/e11_v3_pod_step3_status.log`, `/tmp/e11_v3_pod_step3_collect.json`,
`/tmp/e11_v3_pod_step3_score.json`, `/tmp/e11_v3_pod_step3_confirm.json`
plus corresponding `*_error.log` files. Heartbeat monitor:
`e1-1-v3-pod-step3-monitor`. Acceptance read: V3 pod must show positive
incremental rank signal over the single `iter_analyst` proxy and be competitive
with or better than incumbent `notch_p_exceed` / notch-layer confirmation before
any product wiring.

**V3 A1/A2 small-grid pod result — DONE (2026-07-10).** Collect completed:
`contexts_reused=90`, `pod_collected=90`, `pod_failed_transient=0`,
`non_invertible=0`, `llm_calls=90`; proxy score pooled rank-IC **0.196** over
3 anchors (2021 **+0.313**, 2022 **−0.321**, 2023 **+0.596**; sign 2/3). The
zero-new-LLM kernel confirm completed `cells_confirmed=90`, skips/errors = 0.

| Horizon | Spine IC | Notch IC | V3 pod IC | Δ pod-spine | Δ pod-notch | Incremental pod-spine | Incremental pod-notch | Δ CRPS pod-spine | Δ CRPS pod-notch | Sign pod≥notch |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 180d | −0.024 | +0.007 | +0.003 | +0.027 | −0.004 | +0.205 | +0.049 | +3.6% | +1.1% | 1/3 |
| 365d | +0.015 | +0.047 | +0.040 | +0.025 | −0.007 | +0.227 | +0.054 | +1.6% | +1.3% | 2/3 |

Read: **small-grid Step 3 does not clear product-wiring acceptance.** The V3
A1/A2 pod carries a real incremental-over-spine signal, but the production notch
layer remains slightly better on absolute rank-IC and CRPS at both horizons.
The failure is concentrated in the same 2022 macro/duration regime, so the next
productive move is not more blind analyst seats in isolation; it is the shared
research substrate / segment-aware regime intelligence, or a bridge repair that
uses the pod's incremental signal without letting it worsen calibrated pricing.

**Step-3 bridge diagnostic — DONE (2026-07-10, zero new LLM calls).**
Added `v3_pod_bridge_diagnostic.py` and ran it over the same 90-cell cache
(`/tmp/e11_v3_pod_bridge_diag.json`). The pod's raw proxy is a real improvement
over the original single `iter_analyst` proxy on this exact grid, but the problem
is regime/sector exposure, not lack of analyst-seat sophistication:

| Horizon | Signal | Pooled IC | Sector-neutral IC | 2021 IC | 2022 IC | 2023 IC |
|---|---|---:|---:|---:|---:|---:|
| 180d | pod proxy | +0.179 | +0.144 | +0.176 | −0.286 | +0.648 |
| 180d | notch proxy | +0.076 | +0.096 | +0.026 | −0.261 | +0.465 |
| 180d | iter proxy | +0.139 | +0.156 | +0.125 | −0.354 | +0.646 |
| 180d | pod regime-gated | **+0.254** | +0.153 | +0.188 | −0.074 | +0.648 |
| 180d | pod-minus-notch | +0.226 | +0.051 | +0.306 | +0.007 | +0.366 |
| 365d | pod proxy | +0.196 | +0.148 | +0.313 | −0.321 | +0.596 |
| 365d | notch proxy | +0.110 | +0.136 | +0.175 | −0.283 | +0.438 |
| 365d | iter proxy | +0.140 | +0.113 | +0.190 | −0.346 | +0.576 |
| 365d | pod regime-gated | **+0.269** | +0.155 | +0.330 | −0.118 | +0.596 |
| 365d | pod-minus-notch | +0.196 | +0.006 | +0.280 | +0.051 | +0.256 |

2022 diagnosis: pod's top-ranked names were LLY (worked) plus NVDA/AMD/AVGO/CRM/
AMZN/MSFT (failed hard in the rate-duration shock), while bottom pod names
included XOM/PEP/MRK/DE/CAT, several of which held up or rallied. Sector-neutral
IC in 2022 is positive even when raw IC is negative, confirming that the analyst
pod's name-level reasoning has signal but is swamped by sector/regime exposure.
Conclusion: salvage V3 first as a **ship-dark raw/rank overlay with regime/sector
conditioning**, not as a pricing author. The next productive implementation is
the shared research substrate / segment-aware regime layer, then a pre-registered
LOO-safe version of the regime gate; do not tune the current coarse gate into
production from three anchors.

**Shared-substrate first slice — DONE (2026-07-10).** Added
`shared_research_substrate.py`, a deterministic/PIT-safe substrate artifact that
joins macro gate, sector-cycle tilt, and `company_segments` as-of segment mix
into exposure channels (`duration`, `inflation_beneficiary`,
`consumer_discretionary`, `capex_cycle`). Important implementation detail:
segment reads are bounded to `period_end <= anchor`; the existing live
`segment_engine.get_segment_historicals()` is intentionally not used in the
backtest path because it returns latest segments. The first attempted blend
added sector pressure even when macro pressure was quiet and underperformed; it
was corrected so sector/segment exposure **modulates** macro pressure instead of
creating standalone pressure. Cached rerun on the same 90-cell pod grid:

| Horizon | pod substrate-gated IC | Sector-neutral IC | 2021 IC | 2022 IC | 2023 IC | Compare crude gate |
|---|---:|---:|---:|---:|---:|---|
| 180d | +0.250 | **+0.155** | +0.168 | −0.065 | +0.648 | crude +0.254 / SN +0.153 |
| 365d | +0.264 | **+0.167** | +0.311 | −0.114 | +0.596 | crude +0.269 / SN +0.155 |

Read: the substrate gate nearly matches the coarse regime gate on pooled IC and
improves sector-neutral IC, while carrying the correct versioned/provenance
shape for the future macro/industry brief system. Still not product-wiring proof
because this is only three anchors and the 2022 raw IC remains negative. Next
bar: run the substrate-gated pod overlay on the broader 9-anchor cache (where
pod rows exist only for 3 anchors today, so either collect more pod cells or use
the already-journaled single-proxy overlay as the broadened substrate test).

**Broadened substrate validation — DONE (2026-07-10, zero new LLM calls).**
Added `substrate_overlay_validation.py` and ran it on the already-cached
9-anchor single `analyst_proxy` grid: **744 rows**, **388 with historical
segment-mix rows** available as-of. This validates substrate generalization
without paying for more V3 pod calls.

| Horizon | Raw proxy IC / SN | Coarse gate IC / SN | Substrate gate IC / SN | Sign |
|---|---:|---:|---:|---|
| 180d | 0.222 / 0.186 | 0.231 / 0.186 | **0.232 / 0.186** | 8/9 positive |
| 365d | 0.197 / 0.170 | **0.206 / 0.169** | **0.206 / 0.169** | 7/9 positive |

Per-anchor read: the substrate gate preserves most added-anchor performance
better than the original coarse gate (2017 180d 0.189 vs raw 0.192; 2025 180d
0.086 vs raw 0.087), and materially rescues 2022 vs raw (180d −0.162→−0.029;
365d −0.238→−0.074), but it still slightly hurts several non-shock anchors and
does not improve sector-neutral IC. Conclusion: **substrate gate is a valid
ship-dark/provenance-bearing overlay candidate, not a product-wiring winner
yet.** It justifies expanding the shared-substrate data model (industry brief
vintages + segment→industry mapping), but does NOT justify collecting more V3
pod cells solely to chase the current gate.

**Substrate-fed V3 A1/A2 pod collect — DONE (2026-07-11).** After topping up
provider credits, the existing detached Fly worker resumed cleanly and finished
the 90-cell substrate-fed pod collect under
`ANALYST_POD_SUBSTRATE_CONTRACT_HASH =
analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720`: counts **90/90**,
transient/provider failures **0**, then zero-new-LLM `kernel_confirm` completed
with `cells_confirmed=90`, skips/errors null. Proxy score improved modestly:
pooled rank-IC **0.167** over anchors 2021 **+0.265**, 2022 **−0.255**, 2023
**+0.491** (sign 2/3). Kernel-confirmed read:

| Horizon | Spine IC | Notch IC | Substrate pod IC | Δ pod-spine | Δ pod-notch | Incremental pod-spine | Incremental pod-notch | Δ CRPS pod-spine | Δ CRPS pod-notch | Sign pod≥notch |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 180d | −0.024 | +0.007 | **+0.014** | +0.038 | +0.008 | +0.203 | +0.134 | +3.0% | +0.5% | 3/3 |
| 365d | +0.015 | +0.047 | **+0.047** | +0.032 | +0.001 | +0.197 | +0.120 | +1.4% | +1.1% | 2/3 |

Read vs the non-substrate pod: the shared substrate **helped the actual A1/A2
analyst pod rank bridge** (180d pod IC +0.003→+0.014 and pod-minus-notch
−0.004→+0.008; 365d +0.040→+0.047 and pod-minus-notch −0.007→+0.001). It also
materially lifted incremental pod-minus-notch IC (180d +0.049→+0.134; 365d
+0.054→+0.120). However, CRPS is still worse than spine and notch at both
horizons, so **this is a rank-layer/bridge win, not a pricing-layer win**. Small-
grid Step 3 is upgraded from "fails against notch" to "passes the rank comparator
narrowly, fails calibrated distribution/CRPS"; product wiring remains
ship-dark/journal-only until the assumption→kernel bridge or trust-shrink
aggregation can preserve the rank signal without degrading distribution scores.

**Substrate-pod rank overlay journaling — DONE (2026-07-11).** Added a distinct
ledger identity for substrate-fed pod rank overlays:
`analyst_pod_substrate_proxy_rank_overlay:v1` with
`overlay_family='analyst_pod_substrate_proxy'` and
`signal_name='pod_substrate_proxy'`. The generic overlay journaler now accepts
model-version / overlay-family / signal-name / source-seat-id controls, and the
pod bridge diagnostic accepts `--pod-hash` so future pod variants can be scored
without code edits. Focused tests passed. Fly deploy succeeded, dry-run loaded
**90** cached substrate-pod rows and shaped **180** horizon rows with zero skips;
write inserted **90 rows @180d** and **90 rows @365d** into `forecast_ledger`.
Verification sample shows `ship_dark=true`, `does_not_affect_price=true`,
`source_contract_hash=analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720`,
and run_ts span **2021-01-04 → 2023-01-03**. This starts forward-style evidence
for the substrate A1/A2 pod as a rank overlay while keeping it out of headline
price distributions.

**Substrate-pod bridge diagnostic — DONE (2026-07-11, zero new LLM calls).**
Generalized `v3_pod_bridge_diagnostic.py` with `--pod-hash` and ran it against
the substrate-fed pod cache (`/tmp/e11_v3_pod_substrate_bridge_diag.json`, 90
rows). The bridge read agrees with the kernel-confirm result: the substrate pod
has usable rank signal, and regime/substrate gating is the strongest cached
rank surface, but this remains overlay evidence rather than a priced
distribution promotion.

| Horizon | pod_proxy IC / SN | pod_substrate_gate IC / SN | pod_regime_gate IC / SN | pod_minus_notch IC / SN | notch_proxy IC / SN |
|---|---:|---:|---:|---:|---:|
| 180d | 0.131 / 0.167 | 0.172 / 0.175 | **0.183 / 0.181** | 0.109 / 0.134 | 0.076 / 0.096 |
| 365d | 0.167 / 0.166 | 0.201 / 0.174 | **0.216 / 0.176** | 0.143 / 0.107 | 0.110 / 0.136 |

Decision: journal the substrate-pod raw proxy now (done), keep the gated variants
as eval-only candidates until we have a broader pod grid / LOO-safe acceptance,
and focus the next bridge repair on **trust-shrunk rank-overlay-to-conviction**
rather than letting analyst-authored fair values directly move the distribution
center.

**Trust-shrunk rank bridge sweep — DONE (2026-07-11, zero new LLM calls).**
Added `trust_shrink_overlay_sweep.py`, which tests conservative bridges of the
form `score = notch_z + λ·(candidate_z - notch_z)`: the incumbent notch rank
signal remains the anchor, and the substrate pod's disagreement enters only by
trust coefficient `λ`. Focused tests passed; Fly deploy succeeded; full output
saved to `/tmp/e11_v3_pod_trust_shrink_sweep.json` and constrained output to
`/tmp/e11_v3_pod_trust_shrink_constrained.json`.

Unconstrained sweep (candidates included `pod_p_exceed`, λ up to 1.0) picked
`trust_pod_regime_gate_lambda_1.00` in-sample: **180d IC/SN 0.183/0.181**,
**365d 0.216/0.176**. But LOO exposed instability: the held-out 2022 fold
selected `pod_p_exceed_lambda_1.00` and scored poorly (about **−0.30 IC** at
both horizons). This is a good warning: do NOT let the selector freely choose
all pod channels on only three anchors.

Constrained sweep (only `pod_regime_gate` / `pod_substrate_gate`, λ≤0.75) is the
current best conservative bridge:

| Horizon | Best constrained signal | Full IC / SN | LOO IC / SN | LOO selected signals | SN sign |
|---|---|---:|---:|---|---:|
| 180d | `trust_pod_regime_gate_lambda_0.75` | 0.157 / 0.180 | 0.146 / 0.185 | regime λ=.75 2×, substrate λ=.75 1× | 3/3 |
| 365d | `trust_pod_regime_gate_lambda_0.75` | 0.189 / 0.191 | 0.177 / 0.196 | regime λ=.75 2×, substrate λ=.75 1× | 3/3 |

Read: a genuinely shrunk bridge beats raw notch and raw pod on this small grid,
especially sector-neutral, while keeping the selector restricted to interpretable
gated pod surfaces. It still has a negative raw 2022 IC, so this is **not** a
promotion to product pricing. The next acceptance step is product-shaped bucket
scoring (top/bottom spread and sector-neutral spread) for the constrained
λ=.75 bridge, then a broader pod collection only if that economic shape survives.

**Trust-shrink product-shape scoring — DONE (2026-07-11, zero new LLM calls).**
Extended the trust-shrink sweep to score top/bottom quintile spread,
top-vs-universe, and sector-neutral spread. Reran the constrained sweep with
product-shape output saved to
`/tmp/e11_v3_pod_trust_shrink_constrained_product.json`.

| Horizon | Signal | IC / SN | Top-bottom spread | Top-vs-universe | SN spread | Spread sign |
|---|---|---:|---:|---:|---:|---:|
| 180d | notch_proxy | 0.076 / 0.096 | +19.5pp | +11.6pp | +25.4pp | 2/3 |
| 180d | pod_proxy | 0.131 / 0.167 | +21.9pp | +14.7pp | +31.2pp | 2/3 |
| 180d | `trust_pod_regime_gate_lambda_0.75` | 0.157 / 0.180 | +24.5pp | +16.3pp | +29.0pp | 2/3 |
| 365d | notch_proxy | 0.110 / 0.136 | +23.9pp | +17.9pp | +41.6pp | 2/3 |
| 365d | pod_proxy | 0.167 / 0.166 | +30.7pp | +22.6pp | +56.2pp | 2/3; SN 3/3 |
| 365d | `trust_pod_regime_gate_lambda_0.75` | 0.189 / 0.191 | +33.5pp | +26.1pp | +51.6pp | 2/3; SN 3/3 |

Read: the constrained trust bridge improves product-shaped spreads over the
incumbent notch proxy and raw pod proxy, most clearly at 365d and sector-neutral.
The 180d result is positive but not yet clean because one anchor still loses
raw spread. This is enough to justify **broader cached/pod-grid validation** as
the next paid step, but still not enough to wire into headline forecasts or
claim production skill.

**Broader substrate-pod grid validation — DONE (2026-07-11).** Attempted the
9-anchor expansion and found a real harness bug first: `collect_analyst_pod
--dry-run` was writing fake `dry_run_analyst_pod` cache rows. Fixed
`rank_ic_iterate.collect_analyst_pod(dry_run=True)` so dry-runs count would-
collect cells and never upsert analyst rows; added regression coverage. Deleted
only the polluted dry-run rows under
`analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720` (**162 rows**),
preserving the real 2021-2023 pod cache.

Then ran the real paid broadened collect on the 30-symbol / 9-anchor grid.
Result: `n_cells=270`, `contexts_reused=252`, `non_invertible=18`,
`pod_collected=162`, `pod_skipped=90`, `pod_failed_transient=0`,
`llm_calls=162`. Final cache counts: 2017 **25**, 2018 **24**, 2019 **25**,
2020 **28**, 2021 **30**, 2022 **30**, 2023 **30**, 2024 **30**, 2025 **30**;
provider/transient failures **0**. Raw substrate-pod proxy score over all 9
anchors: pooled rank-IC **0.249**, sign **7/9 positive** (2018 and 2022
negative; 2019/2020/2023/2024 strong positive).

Frozen trust-bridge result (`trust_pod_regime_gate_lambda_0.75`, no retuning on
the expanded grid):

| Horizon | Trust bridge IC / SN | LOO IC / SN | Sign | Product spread | Top-vs-universe | SN spread | Notch IC / SN | Notch spread |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 180d | **0.310 / 0.180** | **0.305 / 0.182** | 5/6 | +24.1pp | +11.6pp | +28.9pp | 0.254 / 0.125 | +21.5pp |
| 365d | **0.325 / 0.205** | **0.319 / 0.207** | 5/6 raw, 6/6 SN | +38.8pp | +23.2pp | +53.0pp | 0.260 / 0.154 | +29.2pp |

Important scope note: the trust bridge is notch-anchored, so it scores on the
six anchors where the notch comparator exists (2019-2024); raw pod proxy scores
all nine anchors. The broadened result **strengthens** the rank-overlay case:
the frozen bridge improves IC, sector-neutral IC, and product-shaped spread over
notch, especially at 365d. Remaining blocker: 2022 is still negative in raw IC,
though sector-neutral stays positive. Decision: promote this to the next
ship-dark candidate for forward/rank-overlay evidence; still keep it out of
headline price quantiles until a width/abstention-only pricing experiment clears
CRPS.

Broader rank-overlay ledger backfill also completed: the idempotent journaler
loaded **252** cached substrate-pod rows, skipped the **180** previously-written
2021-2023 horizon rows, and inserted **324** new rows. Verification:
`forecast_ledger` now has **252 rows @180d** and **252 rows @365d** for
`analyst_pod_substrate_proxy_rank_overlay:v1`, run_ts span **2017-01-03 →
2025-01-02**, all `ship_dark=true` / `does_not_affect_price=true`.

**Frozen trust-bridge overlay journaling — DONE (2026-07-12).** Added
`journal_trust_shrink_overlay.py` and model version
`analyst_pod_substrate_trust_regime_lambda075_overlay:v1` for the frozen bridge
`trust_pod_regime_gate_lambda_0.75`. Dry-run shaped **173** notch-anchored
trust rows / **346** horizon rows with payload provenance:
`formula = notch_z + 0.75·(pod_regime_gate_z - notch_z)`,
`source_contract_hash =
analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720`, and
`does_not_affect_price=true`. Write inserted **173 rows @180d** and **173 rows
@365d** into `forecast_ledger`, run_ts span **2019-01-02 → 2024-01-02**. This
is now the actual ship-dark rank-overlay candidate to accrue forward evidence,
separate from raw pod proxy.

**Broader substrate-pod kernel confirm — DONE (2026-07-12).** Ran the
zero-new-LLM priced-distribution confirm on the broader E1.1 pod cache. It
completed cleanly with **252 cells confirmed** and no reported skips/errors.
Effective priced-comparator scoring remains the notch-anchored **2019-2024**
slice, because that is where pod, notch, kernel pricing, and realized outcomes
all intersect.

| Horizon | Spine IC | Notch IC | Priced pod IC | Pod - notch IC | Pod incr vs spine | Pod incr vs notch | Pod CRPS vs notch | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 180d | -0.081 | -0.039 | -0.050 | -0.011 | +0.135 | +0.028 | +0.58% worse | Do not promote priced pod distribution |
| 365d | -0.038 | -0.010 | -0.009 | +0.001 | +0.172 | +0.082 | +0.78% worse | Do not promote priced pod distribution |

Interpretation: the analyst pod contains useful incremental rank information
over the spine and some incremental information over the notch layer, but
forcing its assumptions through the deterministic pricing kernel still degrades
CRPS. Keep the pod/trust bridge for rank, abstention, and width modulation
first; do not use it to move the headline p50/fair-value center yet.

**Spot-aware translation diagnostic — DONE (2026-07-12).** Added a separate
diagnostic analyst-pod arm that exposes only PIT anchor-date spot context to the
A1/A2 seats while preserving notch-only output and a separate cache identity:
`analyst_pod_substrate_spot_v3_cd1f82b70640a8606a662541515b966d`. Focused tests
passed locally (`test_analyst_seat_v3.py`, `test_rank_ic_iterate.py`: **41
passed**) and the API image was deployed to Fly.

Smoke collect on the 10-symbol / 3-anchor Step-3 slice
(`AAPL,AMAT,AMD,AMZN,AVGO,CAT,COP,COST,CRM,CVX` × `2021-2023`) completed:
**30/30** pod rows, **30** contexts reused, **0** transient/provider failures,
**30** pod calls. Raw proxy score for the spot-aware arm was pooled rank-IC
**0.100**, sign **1/3 positive** (`2021 -0.037`, `2022 -0.399`,
`2023 +0.736`).

Same-slice zero-new-LLM kernel confirm versus the existing price-blind substrate
pod:

| Horizon | Arm | Analyst IC | Analyst - notch IC | Analyst incr vs spine | Analyst incr vs notch | Analyst CRPS vs spine | Analyst CRPS vs notch |
|---|---|---:|---:|---:|---:|---:|---:|
| 180d | Price-blind substrate pod | -0.057 | +0.008 | +0.115 | +0.352 | +4.32% worse | -0.67% better |
| 180d | Spot-aware substrate pod | -0.072 | -0.007 | -0.109 | +0.173 | +4.33% worse | -0.66% better |
| 365d | Price-blind substrate pod | -0.018 | +0.004 | +0.017 | +0.108 | +3.67% worse | +2.38% worse |
| 365d | Spot-aware substrate pod | -0.016 | +0.006 | -0.108 | +0.048 | +1.62% worse | +0.36% worse |

Read: giving the analyst seats anchor-date spot does **not** fix the
assumption-to-price bridge. It appears to improve 365d CRPS relative to the
price-blind pod on this tiny slice, but the priced distribution still loses to
the spine and is not robust on incremental rank. The failure is therefore less
likely to be "the analyst was missing the spot price" and more likely a
magnitude/calibration problem in how authored notches are translated into the
kernel's p50/width/skew. Next bridge work should be width/abstention-only and/or
a learned monotone mapping from rank signal to distribution adjustments, not a
full non-price-blind analyst promotion.

**Price-bridge calibration diagnostic — DONE (2026-07-12).** Added
`price_bridge_calibration.py`, a zero-new-LLM diagnostic that reprices cached
spine/notch/analyst arms once, then scores synthetic post-kernel bridge variants:
full quantile shrink toward analyst, p50-only shrink with notch width preserved,
and width-only notch interval scaling. Added focused tests
(`test_price_bridge_calibration.py`) and deployed to Fly.

Smoke slice (`10 symbols × 2021-2023`, 30 cells) already pointed away from
analyst p50 movement: at 365d, `width_only_mult_0.75` beat both spine and notch
on CRPS, while center-shrink and quantile-shrink variants did not solve the
pricing problem.

Scoped notch-comparable replay (`2019-2024`, **173 cells**, zero skips/errors,
zero LLM calls) confirmed the same result:

| Horizon | Best CRPS variant | CRPS | vs notch | vs spine | Coverage | Rank IC | Read |
|---|---|---:|---:|---:|---:|---:|---|
| 180d | `width_only_mult_0.75` | 41.833 | **-2.42%** | **-1.43%** | 0.675 | -0.038 | Narrowing the notch interval helps; analyst center movement does not |
| 365d | `width_only_mult_0.75` | 42.989 | **-2.73%** | **-3.04%** | 0.739 | -0.013 | Same conclusion, stronger |

Attribution: analyst and notch p50 absolute error are both worse than spine
(`180d`: analyst 50.9pp, notch 51.2pp, spine 49.8pp; `365d`: analyst 53.3pp,
notch 53.4pp, spine 52.9pp), while their p10-p90 intervals are slightly wider
than spine. This says the immediate pricing improvement is **not** "trust the
analyst p50 more"; it is to recalibrate interval width. Next implementation
candidate: a ship-dark width-calibration overlay, initially fixed
`width_mult=0.75` on the notch/spine-priced distribution, then LOO-tested by
anchor/sector before any live promotion.

**Width-calibration overlay journaling — DONE (2026-07-12).** Added
`journal_width_calibration_overlay.py`, a zero-new-LLM journaler for the fixed
width-only pricing candidate. It reads cached notch-layer seats, replays the
deterministic kernel, keeps the notch p50 fixed, and writes
`common.scale_quantile_width(..., scale=0.75)` as separate ship-dark
`price_quantiles` rows under
`price_width_calibration_notch_width075:v1`. Focused tests passed
(`test_journal_width_calibration_overlay.py`: **3 passed**).

Execution on Fly:

- Dry-run shaped **346** rows, **0** errors.
- Write completed with **173 cells**, **346 horizon rows**, **14 skipped
  missing/unusable horizon rows**, **0** errors.
- Ledger verification:
  - `180d`: **173 rows**, run_ts `2019-01-02 → 2024-01-02`
  - `365d`: **173 rows**, run_ts `2019-01-02 → 2024-01-02`
- Payloads carry `ship_dark=true`, `does_not_affect_price=true`,
  `basis='ship_dark_width_calibration'`, source contract
  `notch_layer_v1_e0fc8bb866e79208ec8f5a3ab0b47bc7`, and calibration metadata
  `{kind: width_only, width_mult: 0.75, center_source: notch_p50}`.

Decision: this is now the first scoreable price-quantile ship-dark overlay that
actually improved CRPS in the PIT diagnostic. Keep it out of live published
prices until resolver/forward scoring confirms it on future rows and LOO/sector
checks do not show unacceptable coverage loss.

## 0. The claim, and the falsifiable bar

**Goal.** For held/coverable US equities, forecast the return *distribution* at the
180–365d horizon in the **top percentile of institutional forecasters** — measured
on a forward, leakage-controlled ledger, not a demo.

**The honest bar** (grounded in the incumbent baseline from the redesign work):
sell-side 12-month targets run ~**39–45% MAE**, **+15pp optimism bias**, and carry
**no calibrated intervals**. So "top percentile" is concretely:
- engine realized **pinball/CRPS @365d ≥ the 99th percentile** of the *individual*
  sell-side analyst accuracy distribution (not just the consensus), AND
- **|bias| < 5pp** (vs analysts' +15pp), AND
- **P10–P90 coverage 75–85%** (analysts give points, not intervals — any calibrated
  interval is strictly more decision-useful; CRPS formalizes the win), AND
- **beat the consensus + momentum + naive deterministic-seat baselines** already on
  the ledger at each horizon.

**Explicit NON-goals** (the traps): short-horizon (7–30d) alpha — that is
flow/microstructure, quant/HFT turf, and the Bloomberg/speed fight the product
loses; beating hedge-fund Sharpe; emitting price predictions as trading signals.
The edge is **fundamental, at the long end**; short horizons ship with wide bands
and low conviction, never as the marketed claim.

## 1. The architectural shift

**From** a single 365d distribution centered on the inversion reverted toward the
base-rate cohort mean by a *global* `XE_FV_REVERSION_WEIGHT` (the value trap — it
mean-reverts against real factors and is structurally bearish on winners).

**To** a multi-horizon term structure whose center, odds, and width are adjusted by
a **factor layer** of price-blind forward signals, each a *ledger-scored hypothesis*.

The load-bearing change: **the reversion becomes factor-conditioned, not a global
constant.** A name with a *verified forward catalyst* (demand inflection, accelerating
revisions) reverts LESS — the market's rich pricing is earned; a name with no
forward signal reverts toward base rates as today. This is the direct fix for the
value trap and the NVDA problem: the fair value can "see" a demand surge once the
signal is legible, and stays humble (wide, low-conviction) when it is not — instead
of blindly shorting every S-curve.

## 2. The factor layer

Each factor: a PRICE-BLIND signal → the distribution term it adjusts → the engine
that produces it → how the ledger scores it. Factors are ADDITIVE and each is a
hypothesis; a factor that does not improve 180–365d calibration is down-weighted by
realized skill (same discipline as the grader seats — no factor is assumed good).

| Factor | Signal source (⚙ = built) | Adjusts | Fixes |
|---|---|---|---|
| **Forward demand / TAM inflection** | real-economy depth engine ⚙ (industry_outlook, value-chain, FRED) | growth-persistence prior + optionality/width + the reversion conditioner | the NVDA value trap |
| **Macro regime / liquidity** | Macro Research Desk ⚙ (regime_outcomes, macro_view) | regime-conditioned base-rate cohort selection + rerating term | "why is the whole market bid" |
| **Rates path** | WACC term-structure curve ⚙ (`wacc_curve_bps`) | the discount curve, conditioned on the forward rate path | rate-sensitive multiples |
| **Revision momentum** | consensus estimate revision trend (`consensus_estimates` deltas) | the odds + center — accelerating upgrades shift p_beat + fv up | the fastest legitimate "market sees something" proxy |
| **Input costs / commodities** | FRED + commodity forwards | margin path for margin-sensitive sectors | energy/materials/industrials |
| **Supply / dilution** | share-count + IPO calendar | per-share adjustments | buyback/dilution mispricing |
| **Positioning / flow** | short interest, options, momentum | ONLY the short-horizon term-structure points | reported low-conviction; NOT the edge |

## 3. The multi-horizon term structure

Emit distributions at **7 / 30 / 60 / 90 / 180 / 365d**. The engine's edge and the
marketed claim = **180–365d** (fundamentals dominate). The fundamental 365d
distribution is the anchor; shorter horizons converge toward it fundamentally, with
a flow/technical overlay only for 7–30d — each horizon independently ledger-scored.
Report the near-term points with honest wide bands; never stake the brand on beating
HFTs at 7d.

## 4. Forward ledger + adjudication

- Extend `forecast_ledger` to record a forecast at EACH horizon with the full
  distribution.
- Score each horizon: CRPS + pinball + directional + coverage vs FROZEN baselines —
  consensus target (365d), momentum, naive, AND the **individual-analyst panel**
  (each sell-side target scored the same way → the percentile benchmark).
- Closed feedback: factor weights + the reversion-conditioner are updated by realized
  skill (isotonic + skill-weighting, the seat machinery). A factor earns weight only
  by improving calibration on the ledger.

## 5. The vintage/leakage fix — REQUIRED, and the reason "iterate now" isn't free

**The blocker found 2026-07-05:** there are NO historical point-in-time vintages —
`consensus_estimates.fetched_at` is entirely 2026-03+, so every backtest anchor leaks
(engine PIT `leakage_score` 0.64 at 2022; even 2025 anchors use consensus dated 9
months into the forecast horizon). **Retrospective skill cannot be measured cleanly.**

**Fix:** at each forecast, snapshot the FULL input state — consensus vintage, cohort
snapshot, every factor value, macro state — immutably into the ledger row. From today
forward, every forecast is reproducible and leakage-free, so **the forward ledger IS
a clean, growing backtest.** ~2 quarters → a clean 180d track; ~1 year → a clean 365d
track + clean multi-anchor history to iterate factors fast. This is what earns the
"iterate now" loop — we start building the clean history today, since it doesn't exist
in the past.

## 5.5 The development loop + anti-overfit protocol (the guardrail that makes "iterate on backtests" safe)

The loop: `build a factor (ship-dark, frozen weights) → mechanism-check + walk-forward backtest →
update this plan → next factor`. Sequence the **deterministic backbone to top-percentile in
walk-forward backtests FIRST**, then the LLM layer — because the deterministic part is the part we
can backtest *cleanly* (see the LLM caveat below).

**The one rule that keeps the loop honest — TUNE and GRADE on SEPARATE data (not "never tune").**
Tuning is NOT leakage and NOT intrinsically force-fitting — it is just optimization, and weight-
tuning is a legitimate, expected lever of iterative improvement. The failure mode is *tuning and
grading on the SAME data*: the moment you pick weights to minimize CRPS on a fold and then report
that fold's CRPS, it stops being out-of-sample and the estimate turns optimistic (Goodhart /
multiple-testing / garden-of-forking-paths). The fix is protocol, not abstinence:
- **Separate tune / validate / test.** Three-way split (tune on train → select on validation →
  touch test ONCE) or NESTED WALK-FORWARD CV (tune on the past, evaluate on the next window, roll).
  Done this way tuning IS the improvement engine — "optimize on train, confirm on held-out" are two
  halves of one CV loop, not opposites. (The earlier "v1/v2/v3 on the same 9 anchors" worry was
  exactly *tune-and-grade-on-the-same-tiny-sample* — the fix is the split, not freezing weights.)
- **Budget tuning to sample size.** 3 weights on 122 records is fine; 30 is noise-fitting. Grow the
  anchor grid + universe to buy tuning headroom.
- **Pick the right objective.** Tune to CALIBRATION (CRPS/pinball), NOT bias-to-zero — forcing the
  center to recent realized returns fits noise and can destroy the legitimate fair-value signal.
- **Two OUR-SETUP caveats (reasons to tune carefully NOW, not to freeze):** (1) the interval-
  calibration map / cell-skill table are still fit on all-history resolutions → a residual leak that
  CANCELS in a paired A/B but NOT when tuning against absolute CRPS/bias → make the calibration layer
  PIT before aggressive absolute-metric tuning; (2) small n (122 test / 230 total) → modest tuning
  only until the grid grows.
- **Backtest = necessary, not sufficient.** A held-out walk-forward number is the DEVELOPMENT gate;
  the forward, vintage-snapshotted ledger (§5) stays the FINAL arbiter for any *public* claim.

**The LLM-layer caveat + how to backtest it anyway (why the deterministic backbone comes first).**
The deterministic backbone backtests cleanly — we control its inputs (vintage consensus, as-of
reads). The LLM layer does NOT: a 2026 model has *training-data* leakage — it knows 2022 happened
when anchored at 2021. **Methodology (founder-set 2026-07-05):** backtest the LLM layer with models
whose training cutoff **C ≤ the anchor A** (pre-cutoff / "inferior" models) + blind/as-of evidence
packs. A pre-cutoff model is a *handicapped* forecaster, so clearing the bar with it is a **lower
bound** — validate the architecture handicapped, then deploy forward with the latest/superior model.
- **What it validates:** the architecture's *signal-extraction* (do seats + blind packs + aggregation
  turn as-of info into a better distribution?) — the hard, wiring-level part. **Calibration** (width,
  coverage) is tuned *forward* on the ledger via the isotonic/skill-weighting layer. Clean split:
  backtest proves signal-extraction; forward ledger calibrates the specific model.
- **Asymmetric signal:** PASS is strong (works even handicapped); FAIL is ambiguous (bad architecture
  vs model too weak to run the seats) — do NOT abandon an architecture on a weak-model fail.
- **Narrow/recent window (capability floor):** pre-cutoff models weaken as anchors age; below ~2023
  no model is both pre-cutoff AND capable of the seat reasoning. So the LLM layer gets a
  **recent-regime spot-check, not a full-cycle backtest** — the deterministic backbone must carry the
  multi-regime robustness. (Another reason it comes first.)
- **Fuzzy cutoffs:** reported cutoffs are approximate + leak in practice → buffer the anchor well
  after the stated cutoff + probe for post-cutoff knowledge (as in the Opus-4.1-@-2024-08 blind test).
Implication: push maximum skill into the deterministic backbone (rigorously, full-cycle
backtestable); expand the LLM layer only after the backbone clears the walk-forward bar, then
validate it lower-bound-style on the recent pre-cutoff window and calibrate forward.

## 6. NVDA-class handling: humility + speed, not prophecy

Nothing could price NVDA pre-ChatGPT (the information didn't exist). A great system
does two tractable things instead:
- **Humility** where the forward path is genuinely uncertain (high forward-demand
  uncertainty, S-curve frontier, wide analyst dispersion) → widen the band, drop
  conviction, flag "the market is pricing an inflection we can't yet verify." Never
  confidently short an S-curve.
- **Speed** — fast belief updates on new signal (revision-momentum breaks,
  demand-inflection detectors, guidance surprises) via the `belief_update` engine ⚙
  extended with the factor signals, so the fair value + conviction move the day the
  signal becomes legible.

## 7. Proving "top percentile"

Benchmark = the individual sell-side analyst 12-month targets (FMP + `analyst_rankings`),
each scored on realized ~365d accuracy. The engine's 180–365d forecast scored identically.
Top-percentile = engine pinball/MAE ≥ 99th pct of the analyst distribution, |bias| < 5pp,
coverage 75–85%. Two arbiters, in order (§5.5): the **walk-forward backtest** (deep 1998+
history, leak-controlled by §5, held-out regimes) is the **development** arbiter we iterate
against now; the forward, vintage-snapshotted **ledger** is the **final** arbiter for any
*public* claim. Pre-registered either way.

**Index-relative diagnostic (SECONDARY validation, NOT the primary bar or a marketed claim).**
Calibration answers "are the probabilities honest?"; this answers "is there money in the honesty?"
— a reality-check that the forecast skill is economically real, not just repackaged factor beta.
Method: a long-ONLY forecast-tilt portfolio (overweight top expected-return/undervalued, no
shorting — matches the product) vs SPY; report Sharpe / information ratio / max drawdown +
**Fama-French attribution** (alpha vs value/momentum/quality/size beta). Under the SAME
walk-forward + PIT discipline, **survivorship-adjusted** (include delisted names) and **net of
turnover/costs**. CAUTIONS: (1) a portfolio-alpha number is the MOST overfit/leak-prone metric
(one gameable bottom line) → trust a GOOD result LEAST; demand it survive held-out regimes.
(2) Positioning: index-beating is NOT the goal — making it the goal drifts the product toward a
stock-picker/trading tool (against the vision) + advice/regulatory exposure + the comparison
fights we lose. **The product-aligned form of "better risk-adjusted returns" is on the user's OWN
holdings** — the engine's downside-aware distributions + conviction help size positions and avoid
fat-left-tail names → better Sharpe / lower drawdown on the book they already hold (the ACC loop),
NOT beating the index in raw terms.

## 8. Phasing (backbone-to-backtest-bar first, THEN the LLM layer; each factor flag-gated + frozen-weights until scored)

**Stage I — deterministic backbone, iterated against the walk-forward backtest (WHERE WE ARE):**
0. **Walk-forward harness (the immediate next build).** Upgrade from eyeballed hit-rate/coverage on
   9 anchors → train/test regime splits + CRPS/pinball + the individual-analyst-panel baseline
   (§5.5, §7). This is the measurement enabler; without it, adding factors is overfit-prone.
   *(Also in-flight, parallel: vintage snapshotting (§5) + multi-horizon ledger so the FINAL forward
   arbiter starts accruing — but Stage I iterates on the walk-forward backtest, not on waiting for it.)*
1. ✅ **Factor #1 — macro regime** (market temp × name froth) — built, mechanism-validated, ship-dark.
2. ✅ **Factor #2 — sector cycle** (3-layer, cross-sectional extension + deep-history regime) — built.
3. **Next factor (the NVDA fix):** revision-momentum (cheapest legit "market sees something") + the
   real-economy forward-demand signal as the reversion-conditioner → walk-forward score: does it move
   NVDA-class names the right way without overfitting the winners?
4. **Rates + margins:** WACC-path + commodity/input-cost margin factors.
5. **Humility + speed:** S-curve-frontier humility (widen/low-conviction) + fast belief-update.
6. **Short-horizon overlay:** the 7–30d flow layer (honest, low-conviction).
   → **Gate to Stage II:** the deterministic backbone clears the walk-forward top-percentile bar.

**Stage II — LLM layer, added once the backbone clears the bar (backtested with cutoff-matched
models per §5.5's caveat):** more grader seats, better seat reasoning, frontier seat, richer blind
evidence packs — each earning weight by improving calibration, scored cutoff-matched (weaker
evidence than the deterministic backtest → leans on the forward ledger for final proof).

**Stage IIa — rank-overlay bridge discipline (updated 2026-07-10 after 9-anchor
confirm):** the first LLM layer to promote is NOT a priced analyst distribution.
It is raw `analyst_proxy` journaled separately as a rank/conviction overlay. The
sector-level regime gate is NOT product-ready (helps 2022, hurts 2017/2018/2025;
LOO worse than raw), so regime generalization waits for the shared substrate.
Acceptance before product wiring: ship-dark overlay journaling accrues forward
evidence and a true V3 A1/A2 small-grid collect must show incremental rank
signal over the single `iter_analyst` proxy and the incumbent `notch_p_exceed`.
Keep deterministic kernel ownership of calibrated price distributions; full V3
researcher/adversary/arbiter work waits until this bridge is validated or the
shared research substrate exists to provide macro/industry exposure channels
cleanly.

**Shared substrate implementation checkpoint (2026-07-10):** the data-layer
foundation for that substrate is now in repo, still ship-dark. Added additive
migration `20260710_0223` with `research_artifacts` (macro/industry/value-chain
brief vintages), `segment_industry_map` (deterministic segment→industry/value-
chain mapping), and `research_artifact_links` (symbol/anchor provenance for
which vintages were consumed). Added `research_artifacts.py` helpers for stable
content hashing, PIT latest-as-of reads, idempotent upserts, and provenance
links. Updated `shared_research_substrate.py` so `company_segments` remains
anchor-bounded but now enriches each segment with mapped industry, value-chain
role, mapping confidence/source, and exposure channels, falling back to the
existing heuristic rules when no curated map exists. Validation: targeted tests
green (`test_research_artifacts`, `test_shared_research_substrate`,
`test_substrate_overlay_validation`) and wider bridge sanity green
(`test_v3_pod_bridge_diagnostic`, `test_substrate_overlay_validation`,
`test_bridge_regime_gate_sweep`, `test_bridge_composite_sweep`). This does not
turn on product behavior or spend LLM calls; it makes the missing V3 shared
research substrate cache/provenance shape real.

**Shared substrate execution checkpoint (2026-07-11):** deployed the API image
to Fly app `api-morning-silence-6501`; release command completed successfully
and applied migration `20260710_0223`. Seeded the worker DB for the E1.1
9-anchor validation universe using deterministic, ship-dark substrate rows:
401 `segment_industry_map` rows across 96 symbols, 9 `macro_brief` artifacts,
and 126 `industry_brief` artifacts (`model_version =
deterministic_substrate_seed:v1`; source = deterministic heuristic seed, not
frontier LLM research). Reran the same zero-new-LLM 9-anchor validation on Fly
after seeding:
- 744 cached analyst-proxy rows; 388 rows with PIT segment mix.
- 180d: `substrate_gate` pooled rank-IC **0.2321**, sector-neutral **0.1864**,
  sign **8/9**; `coarse_gate` 0.2310 / 0.1864; raw proxy 0.2218 / 0.1858.
- 365d: `substrate_gate` pooled rank-IC **0.2064**, sector-neutral **0.1692**,
  sign **7/9**; `coarse_gate` 0.2058 / 0.1690; raw proxy 0.1968 / 0.1702.
Read: persisted substrate plumbing works and keeps the small pooled lift, but
still does not yet create a material sector-neutral lift. Next improvement must
come from real macro/industry brief content + curated segment/value-chain maps,
not more deterministic heuristic seeding.

**Curated substrate execution checkpoint (2026-07-11):** implemented the first
real shared-substrate content layer:
- Added `value_chain_taxonomy.py`: canonical industries, value-chain roles,
  KPIs, falsifiers, value-capture logic, and macro channel exposures.
- Added `seed_shared_substrate.py`: repeatable zero-new-LLM CLI that seeds
  curated `segment_industry_map` rows and latest-as-of `macro_brief` /
  `industry_brief` research artifacts for a contract/anchor grid.
- Updated `shared_research_substrate.py` to read latest-as-of macro/industry
  artifacts as consumed inputs, expose artifact ids/content in the substrate,
  and compute an experimental artifact-pressure multiplier.
- Tests green locally: taxonomy, research artifacts, shared substrate,
  substrate validation, V3 pod bridge diagnostic, regime gate sweep, and bridge
  composite sweep (`16 passed` on the broader slice).

Deployed to Fly and ran the new CLI on the E1.1 9-anchor universe:
401 curated segment-map rows, 9 macro briefs, 99 industry briefs, 96 symbols,
11 canonical industries. Reran the same zero-new-LLM 744-row validation:
- 180d: `substrate_gate` **0.2311** pooled rank-IC / **0.1868** sector-neutral,
  sign **8/9**; `coarse_gate` 0.2310 / 0.1864; raw 0.2218 / 0.1858.
- 365d: `substrate_gate` **0.2049** / **0.1692**, sign **7/9**;
  `coarse_gate` 0.2058 / 0.1690; raw 0.1968 / 0.1702.
Read: curated taxonomy + actual artifact content are now PIT-replayable and
auditable, but the direct artifact-pressure multiplier does NOT clear the bar
as a product/ranking adjustment. Keep the artifacts as provenance/context for
Stage R/A prompts and for future trust-shrink/challenge logic; do not promote
the direct multiplier without a better held-out result.

**Price bridge / width calibration checkpoint (2026-07-12):** implemented two
zero-new-LLM price-bridge diagnostics. First, `price_bridge_calibration.py`
replayed cached spine/notch/analyst arms and showed the best post-kernel
diagnostic was simply narrowing the notch distribution width by 0.75x:
scoped 6-anchor result was 180d CRPS 41.83 (−2.42% vs notch, −1.43% vs spine,
coverage 0.675) and 365d CRPS 42.99 (−2.73% vs notch, −3.04% vs spine,
coverage 0.739). Journaled this as ship-dark `price_quantiles` under
`price_width_calibration_notch_width075:v1`: 173 rows at 180d and 173 rows at
365d, `does_not_affect_price=true`.

Second, implemented the structural pre-MC input-band calibration path:
`run_engine_pit(..., premc_width_overrides=...)` now has a default-off eval hook
for `driver_sigma_mult`, `terminal_exit_multiple_sd_mult`, and
`seat_delta_mult`, applied before the real aggregator/MC rather than as an
output squeeze. `forecast_aggregator._collect_driver_notches` now preserves
fractional notches so 0.75x shrinkage is not rounded away. Added
`premc_width_calibration_sweep.py` to replay cached notch-layer seats through
the real kernel with zero LLM calls. Focused local tests green
(`test_premc_width_calibration_sweep`, price-bridge, journal overlay,
forecast-aggregator, PIT backtest: 52 tests passed). Deployed to Fly. Smoke on
4 symbols × 2 anchors × 2 horizons completed with 96 kernels, 0 errors/skips:
seat-delta 0.75x improved CRPS vs notch by −3.1% at 180d and −2.4% at 365d;
driver-band 0.75x worsened CRPS. Broad scoped run is now running on worker
`2879694c1d9348` with files `/tmp/e11_premc_width_scoped*`, comparing notch vs
driver 0.75x vs seat 0.75x vs combined 0.75x over the 6-anchor E1.1 grid.

**Bridge improvement execution checkpoint (2026-07-12):** added and deployed two
more zero-new-LLM cached harnesses. `conditional_width_sweep.py` tests whether
global `width_only_0.75` can be improved by simple rule maps over horizon,
regime, valuation-gap bucket, and existing-width bucket. `rank_center_bridge_sweep.py`
keeps the cached notch-layer interval width but moves p50 by small same-anchor
z-scored rank signals from the substrate analyst-pod cache
(`analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720`), testing whether
LLM rank signal can fix center/rank without letting analyst fair values price the
whole distribution. Fixed a harness bug where direct notch-layer confirms return
the priced notch arm as `analyst`, not `notch`; focused tests are green
(`test_conditional_width_sweep`, `test_rank_center_bridge_sweep`, price bridge,
bridge composite: 13 passed).

Smoke on 4 symbols × 2 anchors completed. Conditional width was not promising on
the smoke: global 0.75x worsened CRPS vs notch. Rank-center was promising on the
smoke: `analyst_p_exceed_lam_0.10` improved CRPS vs notch by roughly −5.45% at
180d and −4.58% at 365d while preserving coverage. Full 6-anchor scoped cached
runs are now live on Fly worker `2879694c1d9348`: conditional-width PID 689
(`/tmp/e11_cond_width_scoped*`) and rank-center PID 684
(`/tmp/e11_rank_center_scoped*`). Heartbeat monitor:
`e1-1-bridge-improvement-sweeps`.

**Rank/width validation checkpoint (2026-07-12):** conditional-width and
rank-center scoped sweeps completed. In-sample conditional `regime_gap` width
looked very strong (CRPS roughly −8.4% at 180d and −6.8% at 365d vs notch), but
it is too flexible and was fit/evaluated on the same anchors. Rank-center gave
the more credible signal: `notch_p_exceed_lam_0.20/0.30` and
`notch_proxy_lam_0.20/0.30` moved rank IC from negative to positive while
modestly improving CRPS. Added `rank_width_validation_sweep.py` to run the next
gate: fixed rank-center candidates, combined rank-center+global-width, and
anchor-aware leave-one-anchor-out width-rule selection. The validator avoids the
prior conditional-width bug where multi-anchor bucket scoring could overwrite
same-symbol rows across anchors. Smoke passed on 4 symbols × 2 anchors. Full
6-anchor validation is live on Fly worker `2879694c1d9348`, PID 684, files
`/tmp/e11_rank_width_validation_scoped*`, monitor
`e1-1-rank-width-loo-validation`.

**Rank-width ship-dark journaling checkpoint (2026-07-12):** validation
completed and the fixed candidate cleared the gate versus both notch and global
width-only. Best fixed bridge by CRPS: 180d
`notch_p_exceed_lam_0.20_width_0.75` (rank IC +0.0254, CRPS -4.22% vs notch)
and 365d `notch_proxy_lam_0.20_width_0.75` (rank IC +0.0359, CRPS -3.92% vs
notch). Added `journal_rank_width_overlay.py` to write these as ship-dark
`price_quantiles` under `model_version=price_rank_width_notch_bridge_v1`, with
horizon-specific bridge provenance and `does_not_affect_price=true`. Optimized
the journaler to compute only notch-layer quantiles/signals directly instead of
replaying analyst/spine validation arms. Smoke dry-run and full dry-run were
clean, then the historical write completed on Fly worker `2879694c1d9348`:
346 rows written, 0 skipped, 0 errors, with 173 `forecast_ledger`
`price_quantiles` rows at 180d and 173 at 365d across anchors 2019-01-02
through 2024-01-02. The temporary monitor `e1-1-rank-width-journal-dry-run`
was deleted after ledger-count verification.

**Substrate-fed V3 pod execution checkpoint (2026-07-11):** wired the shared
substrate into the V3 A1/A2 analyst pod as price-blind context, behind
`collect-analyst-pod --use-shared-substrate`, and stored it under a separate
fixed hash (`analyst_pod_substrate_v3_49c89d153f18ea244946bb1e195f6720`) so it
does not overwrite the prior paid pod cache. Local tests green (`33 passed` for
rank-IC/substrate focused slice). Fly dry-run verified zero LLM calls and the
dry-run row was deleted. Started the paid 90-cell collect, then stopped it when
Anthropic returned low-credit errors for A1. Current clean cache state: 45/90
rows collected, with 30/30 for anchor `2021-01-04` and 15/30 for `2022-01-03`;
0 transient/provider-error rows cached. Resume is safe/idempotent after
Anthropic credits are topped up; the same command will skip the 45 clean rows
and collect the remaining 45.

**Shared substrate content execution checkpoint (2026-07-12):** added
`generate_shared_research_artifacts.py` to produce the real shared research
substrate content layer on top of the deterministic segment/value-chain
scaffold. The CLI generates price-blind, vintage-pinned desk macro briefs and
industry/value-chain briefs, normalizes typed claims/source refs, writes through
`research_artifacts` under
`model_version=shared_research_substrate_content:v1`, commits artifact-by-artifact
instead of holding a long DB transaction around LLM calls, and skips exact
existing vintages so resumes do not re-spend. Focused tests are green
(`test_generate_shared_research_artifacts`: 3 passed; broader substrate slice:
10 passed). One paid smoke write succeeded for 2024-01-02 Semiconductors
(2 LLM calls, 1 macro + 1 industry artifact), and a skip-check rerun made
0 LLM calls with 2 skipped artifacts. Full 6-anchor x 11-industry content write
is now running locally from `services/api` as PID 92024 with progress/output
files `/tmp/e11_shared_artifacts_progress.json`,
`/tmp/e11_shared_artifacts_write.json`, and
`/tmp/e11_shared_artifacts_error.log`. The full write completed with code 0:
70 LLM calls, 6 macro briefs, 66 industry briefs, 2 exact-vintage skips, and
0 errors. DB verification shows `research_artifacts` now contains 6
`macro_brief` rows and 66 `industry_brief` rows for
`model_version=shared_research_substrate_content:v1`, covering 2019-01-02
through 2024-01-02 across the 11 curated industries. The existing heartbeat
monitor `e1-1-broad-notch-rank-width-validation` was also watching the broad
cached notch rank-width validation; that kernel run completed all 1152 rows
with 0 LLM calls, but the first result parse showed null scoring metrics, so
the broad-validator aggregation needed a harness fix before its validation
readout could be trusted. Root cause: the broad notch bridge row builder priced
valid distributions but omitted `realized_180d_return` / `realized_365d_return`,
so the scorer dropped every row. Patched `journal_rank_width_overlay.py` to
attach realized returns from `xe_iter_context` / feature cache, deployed the fix,
and verified a smoke run now has nonzero rank/score counts.

**Broad rank-width validation and v2 journal checkpoint (2026-07-13):** fixed
broad validation completed with 0 LLM calls and 534 scored cells per horizon.
The broad cache changed the 365d winner versus the smaller pod-grid validation:
the best fixed CRPS bridge is now `notch_p_exceed_lam_0.20_width_0.75` for both
180d and 365d. Results versus notch: 180d CRPS 42.77 (-3.84%), coverage 0.657,
rank IC -0.003 versus notch rank IC -0.047; 365d CRPS 42.85 (-5.54%),
coverage 0.687, rank IC +0.019 versus notch rank IC -0.033. This clears the
broad gate on CRPS and rank improvement versus notch; 180d is near-zero but not
positive on absolute rank. Updated `journal_rank_width_overlay.py` defaults to
preserve v1 and write a new `model_version=price_rank_width_notch_bridge_v2`
using `notch_p_exceed_lam_0.20_width_0.75` for both horizons. Focused tests
green (8 passed), deployed to Fly, dry-run clean (346 would write, 0 errors),
then wrote v2 ship-dark ledger rows: 346 rows written, 0 skipped/errors. Ledger
verification shows 173 `price_quantiles` rows at 180d and 173 at 365d for v2,
covering 2019-01-02 through 2024-01-02. V1 rows remain intact for comparison.

**Unified scorecard checkpoint (2026-07-13):** added `model_scorecard.py` as the
standard four-category scoring harness for future model iterations. It reads
`forecast_ledger` `price_quantiles`, normalizes rows into
`{model_version, symbol, anchor, horizon, sector, regime, spot, q10/q50/q90,
implied_return, realized_return, realized_price}`, and scores:
distribution quality (CRPS, CRPS skill, pinball, interval score, p50 error),
calibration (p10-p90 coverage, PIT buckets, PIT KS, coverage by regime/sector),
ranking (rank IC, sector-neutral rank IC, sign tests, top/bottom spread), and
economic usefulness (top-quintile return, top-minus-bottom return,
Sharpe-like spread, drawdown path, turnover). It also creates an apples-to-apples
`notch_source` baseline from each ledger row's `source_quantiles`. Focused tests
green (6 passed), deployed to Fly, and wrote `/tmp/e11_model_scorecard.json` +
`/tmp/e11_model_scorecard.md`. First ledger-universe scorecard (692 ledger rows,
1038 canonical rows): 180d v1/v2 are identical, CRPS 41.68 vs notch 43.53
(+4.25% CRPS skill), coverage 0.688 vs notch 0.832, rank IC +0.025 vs notch
-0.046, but sector-neutral IC remains negative (-0.098) and top-bottom spread
remains negative (-3.4%). 365d v2 trades slightly worse CRPS than v1 (43.35 vs
43.24, still +3.64% skill vs notch) for better rank IC (+0.059 vs v1 +0.037 and
notch -0.019) and less-negative sector-neutral IC (-0.033 vs v1 -0.060), while
top-bottom spread remains negative (-2.1%). This makes the tradeoff explicit:
v2 is a better rank bridge, not yet an economically positive portfolio signal.

**V3 pod rank-overlay scorecard checkpoint (2026-07-13):** extended
`model_scorecard.py` to include `forecast_ledger` `rank_overlay` rows as
rank/economic-only entries, leaving distribution and calibration metrics as
`n/a` because these overlays do not publish p10/p50/p90 price quantiles. Focused
tests are green (`test_model_scorecard.py`: 5 passed). Local/prod-DB scorecard
with V3 pod overlays included: 692 price ledger rows + 692 rank-overlay rows,
1730 canonical rows. At 180d, `analyst_pod_substrate_proxy_rank_overlay:v1`
scores rank IC +0.298, sector-neutral IC +0.178, top-bottom spread +25.2%;
`analyst_pod_substrate_trust_regime_lambda075_overlay:v1` scores rank IC
+0.310, sector-neutral IC +0.180, top-bottom spread +24.0%. At 365d,
`analyst_pod_substrate_proxy_rank_overlay:v1` scores rank IC +0.327,
sector-neutral IC +0.211, top-bottom spread +41.1%;
`analyst_pod_substrate_trust_regime_lambda075_overlay:v1` scores rank IC
+0.325, sector-neutral IC +0.205, top-bottom spread +39.3%. This confirms the
current architectural split: V2 remains the better price-distribution model
(CRPS/coverage), while V3 pod/substrate is the better rank/selection overlay and
should be promoted first as a ship-dark rank/conviction/abstention layer rather
than as a headline price-distribution replacement.

**Sell-side target-spread baseline checkpoint (2026-07-13):** extended
`model_scorecard.py` with a scorecard-compatible `sell_side_target_spread`
baseline sourced from PIT `sell_side_ratings.target_low/target_mean/target_high`.
The conversion treats sell-side targets as 12-month forecasts and scales return
space to each scorecard horizon before scoring p10/p50/p90 with the same CRPS,
coverage, rank, and economic metrics as Dawo price distributions. Focused tests
are green (`test_model_scorecard.py`: 6 passed). Initially the production DB had
0 PIT target vintages for the 2019-2024 E1.1 anchors. Ran the existing
idempotent `scripts/backfill_sell_side_ratings.py` over the 96-symbol E1.1
universe with a 2019+ lookback (`--days=2800`): 7403 rows inserted, 967 existing
rows skipped, 0 errors. After backfill, `sell_side_ratings` has 9827
`fmp_backfill_v1` rows, 2923 with non-null target means; historical target
coverage remains sparse before 2022 (0 target symbols at 2019/2020/2021 anchors,
54 at 2022, 72 at 2023, 77 at 2024 before final low/high/mean scoring filters).
The scorecard now surfaces 43 sell-side target vintages, of which 24 cells have
usable low/mean/high spread quantiles for each horizon. Full-table readout:
sell-side target spread CRPS is 27.46 at 180d and 30.77 at 365d, with rank IC
+0.154 and +0.275 respectively, but this is on only 24 scored cells versus 173
for V2. Added `N` to the scorecard markdown to keep this coverage caveat visible.
Overlap-only comparison on the 24 common cells (anchors 2022-01-03, 2023-01-03,
2024-01-02): at 180d, V2 CRPS 46.28 / rank IC -0.187 versus sell-side CRPS
27.46 / rank IC +0.154; at 365d, V2 CRPS 54.14 / rank IC -0.287 versus
sell-side CRPS 30.77 / rank IC +0.275. Interpretation: on the limited cells
where PIT target-spread data exists, the Street spread baseline beats the V2
price bridge on CRPS and rank, but is under-covering (coverage 0.292 at 180d,
0.417 at 365d) and too sparse/late to serve as the full-cycle historical
benchmark yet.

**Street-disagreement scorecard checkpoint (2026-07-13):** extended
`model_scorecard.py` again to synthesize Dawo-minus-Street rank-disagreement
signals wherever sell-side target spread rows overlap another model. For each
anchor/horizon, the scorer rank-normalizes both signals on the common cells and
creates rank-only rows named `<model>_minus_sell_side_rank`; positive means Dawo
ranks the name higher than Street. The markdown now includes a dedicated
sell-side-overlap table with N, model CRPS, Street CRPS, rank IC deltas, and
top-bottom spread deltas. Focused tests are green (`test_model_scorecard.py`:
7 passed). Current overlap readout on the 24 cells with usable Street
low/mean/high target spread: at 180d, V3 pod beats Street on rank
(`pod_proxy` IC +0.365 vs Street +0.154; trust-regime IC +0.379 vs Street
+0.154), while the explicit trust-regime minus Street disagreement signal is
also positive (IC +0.302, sector-neutral +0.084, top-bottom +13.8pp). At 365d,
Street remains stronger on the overlap (`pod_proxy` IC +0.263 vs Street +0.275;
trust-regime IC +0.210 vs Street +0.275), and the explicit disagreement signal
is weak/negative (trust-regime minus Street IC -0.011). Interpretation: the
first sell-side-beating lane is not the V2 price bridge and not 365d
disagreement; it is the V3 pod as a 180d rank/selection overlay, especially when
used to find names it ranks differently from Street. Next gate should focus on
expanding PIT sell-side target coverage and validating whether the 180d V3
disagreement edge survives a broader overlap sample.

**Architecture/path reset for beating Street on price targets (2026-07-13):**
the latest evidence should not be read as "Street owns price targets." It should
be read as: our current price-target stack is underbuilt. The production target
architecture is a full LLM + deterministic equity research desk:

```
PIT evidence pack
  → leak check / vintage snapshot
  → deterministic priors + current Street-implied assumptions
  → shared research substrate
       - Macro / regime brief
       - Sector brief
       - Industry brief
       - Category / product-market brief
       - Value-chain map
       - Company segment-mix join
  → symbol researcher turns substrate + filings/transcripts/guidance into typed claims
  → SOTA analyst pod authors structured assumptions, not free-form targets
       - revenue path by segment/category
       - margin / reinvestment / share-count path
       - WACC / terminal / multiple assumptions
       - scenario probabilities and catalysts
       - explicit Street disagreement and falsifiers
  → deterministic valuation kernels price those assumptions
       - FCF DCF
       - residual income
       - comps / multiple framework
       - SOTP / segment valuation
       - scenario mixture → p10/p50/p90 at 180d/365d
  → trust-shrink + PIT calibration
  → forecast_ledger + scorecard vs Street and internal baselines
```

All shared research layers are first-class, vintage-pinned, scoreable inputs.
Macro, sector, industry, category, and value-chain content should not remain
"prompt vibes"; they must become typed assumption deltas that the deterministic
kernels can price. Example: an AI accelerator category brief + semiconductor
value-chain map + NVDA segment exposure should become explicit data-center
revenue growth, gross margin durability, capex/reinvestment, and terminal
multiple assumptions that a DCF/comps/SOTP kernel prices.

The near-term strategic gates are therefore:

1. **Make Street a real PIT benchmark.** Expand sell-side target-spread coverage
   beyond the current 24 usable overlap cells. Preserve low/mean/high and, where
   possible, individual target events. Score Street itself on CRPS, p50 error,
   bias, coverage, rank IC, and top-bottom spread. The official "beat Street"
   read must be overlap-only.
2. **Upgrade to V4 SOTA analyst assumptions.** For production use today's best
   available frontier models; for blind backtests use the strongest model whose
   cutoff is before the anchor. The analyst pod should see the full PIT pack,
   Street targets/ratings, shared substrate, and deterministic tool outputs, then
   emit structured assumptions plus "why Street is wrong" deltas. It should not
   directly author the published price.
3. **Build Street-grade deterministic valuation kernels.** Replace the current
   weak bridge with sector-appropriate valuation engines: FCF DCF, residual
   income, comps/multiples, SOTP/segment valuation, and scenario mixture. These
   kernels should expose diagnostics, sensitivities, and assumption-implied
   target prices so LLMs can revise assumptions in fundamental space.
4. **Bridge better-than-Street assumptions to price.** Compute Dawo assumption
   minus Street-implied assumption by driver: revenue CAGR, margin path, multiple,
   WACC, reinvestment, buybacks/dilution, and catalyst probability. Learn which
   deltas have PIT skill by sector/horizon/regime, then trust-shrink:
   `published_assumption = prior + λ(skill, driver, sector, horizon) × LLM_delta`.
5. **Promote only if price metrics clear.** A model beats Street only if it wins
   on overlap cells by lower CRPS or p50 absolute error, lower bias, acceptable
   p10-p90 coverage, and non-negative/positive rank and economic diagnostics.
   The current V3 pod rank edge is a useful overlay and evidence that the LLM
   can find differentiated information; the next win must be turning that into
   better priced assumptions.

Concrete next execution sequence:

- Add a `street_overlap_price_target_scorecard` mode that reports p50 absolute
  error, bias, CRPS, coverage, and interval score for V2/V3/V4/Street on the
  exact same cells.
- Extend the shared substrate from macro/industry only into explicit
  sector/category/value-chain assumption channels and persist consumed vintages
  on every pod output.
- Define the V4 analyst assumption schema and cache table: driver-level
  assumptions, Street-implied baseline, Dawo delta, evidence refs, confidence,
  falsifier, and target valuation method.
- Implement valuation-kernel V4 in a harness first, not product: DCF + comps +
  residual income + SOTP/scenario mixture with deterministic pricing and
  p10/p50/p90 output.
- Run a small high-quality overlap grid (2022-2024 first, because Street target
  coverage exists there) comparing Street vs V2 price bridge vs V3 rank overlay
  vs V4 assumption-priced targets.
- If V4 improves price metrics on overlap, broaden the grid and only then write
  ship-dark ledger rows.

Execution checkpoint (2026-07-13):

- Implemented `street_overlap_price_target_scorecard` in
  `services/api/app/evals/model_scorecard.py` while preserving the older
  `sell_side_overlap` key. The overlap panel now reports same-cell CRPS, p50
  absolute error, signed bias, p10-p90 coverage, interval score, rank IC, and
  top-bottom spread for Dawo models versus Street.
- Added the first V4 assumption-to-price harness in
  `services/api/app/evals/v4_assumption_valuation.py`: typed analyst packet
  validation, method-weight normalization, Street-implied return conversion, and
  deterministic scenario-mixture pricing into p10/p50/p90. This is a harness
  contract, not the final Street-grade DCF/comps/SOTP kernel.
- Continued execution: added V4 packet journaling and auditability. New migration
  `v20260713_0224_v4_assumption_packets` creates `v4_assumption_packets`; the V4
  harness now computes stable packet hashes, persists the authored packet plus
  priced result, and journals scoreable ship-dark `forecast_ledger` rows with
  `object_type='price_quantiles'`. This makes V4 assumption-priced targets
  measurable by the existing scorecard without touching production forecasts.
- Continued execution: added `services/api/app/evals/v4_packet_generator.py`,
  the first deterministic bridge from Street targets + cached V3 pod proxy +
  PIT shared substrate into typed V4 packets and scoreable ship-dark price rows.
  This creates the measurable V4 baseline for the next overlap-grid A/B; it is
  intentionally conservative and will be replaced/competed against by the SOTA
  analyst packet collector.
- Tests: `PYTHONPATH=. .venv/bin/python -m pytest
  tests/test_model_scorecard.py tests/test_v4_assumption_valuation.py -q` →
  13 passed.
- Fresh artifacts:
  `/tmp/e11_street_overlap_price_target_scorecard.json` and
  `/tmp/e11_street_overlap_price_target_scorecard.md`.

Latest Street-overlap checkpoint, n=24 usable cells per horizon:

| Horizon | Model | CRPS | Street CRPS | Abs p50 err | Street abs p50 err | Rank IC | Street Rank IC | Read |
|---:|---|---:|---:|---:|---:|---:|---:|---|
| 180d | V2 price bridge | 46.28 | 27.46 | 44.53pp | 17.65pp | -0.187 | +0.154 | Fails Street on price and rank |
| 180d | V3 trust-regime rank overlay | n/a | 27.46 | n/a | 17.65pp | +0.379 | +0.154 | Beats Street rank on overlap; no price distribution yet |
| 365d | V2 price bridge | 54.14 | 30.77 | 52.80pp | 22.54pp | -0.287 | +0.275 | Fails Street on price and rank |
| 365d | V3 trust-regime rank overlay | n/a | 30.77 | n/a | 22.54pp | +0.209 | +0.275 | Trails Street rank on overlap; no price distribution yet |

Decision: the V3 pod signal is not enough by itself. The next milestone is V4:
convert substrate + SOTA analyst reasoning + Street-implied baseline into typed
driver assumptions, then price those assumptions with deterministic valuation
kernels and score only on the Street-overlap cells before any production path is
changed.

V4 heuristic packet write + scorecard checkpoint (2026-07-13):

- Applied additive migration `20260713_0224` and wrote the first ship-dark V4
  packet rows for the bounded overlap subset:
  `assumption_priced_targets_v4_street_pod_heuristic:v1`.
- Scope: 18 symbols × 2022/2023/2024 anchors × 180/365d; output artifacts:
  `/tmp/e11_v4_packet_generator_write.json`,
  `/tmp/e11_v4_street_overlap_scorecard.json`, and
  `/tmp/e11_v4_street_overlap_scorecard.md`.
- Writes: 36 `forecast_ledger` price rows and 36 `v4_assumption_packets` audit
  rows. No errors. By anchor: 2022=4 rows, 2023=14 rows, 2024=18 rows.
- Full V4 row metrics (n=18 per horizon): 180d CRPS 42.89, abs p50 error
  19.67pp, bias −0.46pp, coverage 33.3%, rank IC −0.186, sector-neutral IC
  +0.65; 365d CRPS 51.47, abs p50 error 27.16pp, bias −1.05pp, coverage 27.8%,
  rank IC −0.131, sector-neutral IC +0.60.
- Strict Street low/mean/high overlap (n=9 per horizon): V4 beats Street CRPS by
  about 10% at both horizons: 180d CRPS 41.34 vs Street 45.83, 365d CRPS 56.48
  vs Street 62.70. V4 also reduces p50 error and bias versus Street on that
  strict overlap. However absolute rank IC remains negative (−0.367 at both
  horizons), though still less bad than Street on the same 9-cell overlap
  (Street −0.700).
- Interpretation: the conservative Street-centered V4 bridge is already a
  better calibrated price-distribution baseline than raw Street on this tiny
  strict overlap, but it is not yet a security-selection model. Next iteration
  should preserve the lower CRPS/bias while improving rank/economic selection:
  stronger cross-sectional normalization, sector-neutral pod delta, and real
  SOTA analyst-authored assumption deltas instead of the current heuristic tanh
  proxy.

V4 rank-tilt packet write + scorecard checkpoint (2026-07-13):

- Added and wrote a second ship-dark V4 candidate,
  `assumption_priced_targets_v4_street_pod_rank_tilt:v1`, via
  `v4_packet_generator --bridge-mode sector_rank_tilt`. It keeps the same typed
  packet/pricing harness, but adds a bounded cross-sectional/sector-neutral pod
  rank tilt to the Street-centered assumption packet under a distinct model
  version.
- Scope and coverage matched v1 exactly: 18 symbols × 2022/2023/2024 anchors ×
  180/365d; 36 packets, 36 `forecast_ledger` rows, 36 `v4_assumption_packets`
  rows, 0 errors. Output artifacts:
  `/tmp/e11_v4_rank_tilt_write.json`,
  `/tmp/e11_v4_rank_tilt_scorecard.json`, and
  `/tmp/e11_v4_rank_tilt_scorecard.md`.
- Full V4 rows (n=18 per horizon): at 180d, CRPS improves from v1 42.89 to
  **37.46**, coverage 22.2%, rank IC improves from -0.186 to **-0.084**,
  sector-neutral IC improves from +0.65 to **+0.70**, and top-bottom spread
  improves from +3.1pp to **+13.7pp**. At 365d, CRPS improves from v1 51.47 to
  **45.52**, coverage stays 27.8%, rank IC improves from -0.131 to **-0.002**,
  and sector-neutral IC improves from +0.60 to **+0.95**.
- Strict Street low/mean/high overlap (n=9 per horizon): v2 beats Street CRPS by
  **21.8%** at 180d (35.86 vs 45.83) and **18.5%** at 365d (51.13 vs 62.70).
  It also improves rank versus both v1 and Street on that strict slice: rank IC
  **-0.10** at both horizons versus v1 -0.367 and Street -0.700; top-bottom
  spread turns positive at both horizons (+2.6pp at 180d, +16.5pp at 365d).
- Interpretation: the rank-tilt bridge is a real improvement over the first V4
  heuristic and should replace v1 as the current priced V4 ship-dark candidate.
  It still does not capture the full standalone V3 pod rank edge, so the next
  high-impact step remains real SOTA analyst-authored V4 assumption packets and a
  learned/frozen rank-to-assumption mapping validated out of sample.

V4 rank-tilt LOO validation checkpoint (2026-07-13):

- Added `v4_rank_tilt_validation.py`, a zero-write / zero-LLM validator that
  rebuilds V4 packets in memory, prices them through the same deterministic V4
  valuation harness, and scores fixed plus leave-one-anchor-out rank-tilt
  candidates through `model_scorecard.py`. Artifact:
  `/tmp/e11_v4_rank_tilt_validation.json`.
- Sweep scope: same bounded V4 grid (18 symbols, 2022/2023/2024 anchors,
  180/365d), 44 fixed bridge candidates spanning global-vs-sector rank blends
  and tilt scales 0.00→0.12.
- Fixed current v2 remains a strong improvement over v1: 180d CRPS **37.46**
  versus v1 42.89, rank IC **-0.084** versus -0.186; 365d CRPS **45.52** versus
  v1 51.47, rank IC **-0.002** versus -0.131.
- Best fixed candidates are sector-heavy/sector-only: at 180d,
  `rank_g0.00_s1.00_t0.12` has best CRPS **35.81**, while
  `rank_g0.00_s1.00_t0.10` has best rank IC **-0.013** and top-bottom spread
  **+27.8pp**. At 365d, best CRPS is `rank_g0.50_s0.50_t0.10` at **45.47**;
  best rank variants reach only **+0.009** IC.
- LOO selected candidates confirm the direction but not a precise optimum: CRPS
  selection yields 180d CRPS **37.20** / rank IC **-0.048**, and 365d CRPS
  **46.01** / rank IC **-0.002**. Rank selection yields 180d CRPS **36.01** /
  rank IC **-0.084**, and 365d CRPS **45.98** / rank IC **-0.002**. Verdict:
  the sector-rank tilt is directionally robust, but the sample is too small to
  promote a more aggressive tuned bridge. Keep v2 as the current priced
  ship-dark candidate and spend the next work on broader coverage plus real
  analyst-authored V4 assumptions.

V4 full-grid Street-mean checkpoint (2026-07-13):

- Added a separate `sell_side_target_mean` scorecard comparator so Street
  target-center/rank can be scored on all target-mean cells without requiring
  Street low/high target bounds. The existing `sell_side_target_spread`
  comparator remains the strict interval/CRPS benchmark.
- Broadened V4 from the 18-symbol subset to the full cached 30-name pod grid for
  anchors 2022/2023/2024. Clean full-grid model versions:
  `assumption_priced_targets_v4_street_pod_heuristic_fullgrid:v1`,
  `assumption_priced_targets_v4_street_pod_rank_tilt_fullgrid:v1`, and
  `assumption_priced_targets_v4_street_pod_rank_tilt_balanced_fullgrid:v1`.
  Each wrote 86 rows total (43 cells × 180/365d), 0 errors. Artifacts:
  `/tmp/e11_v4_fullgrid_scorecard.json`,
  `/tmp/e11_v4_fullgrid_rank_tilt_validation.json`,
  `/tmp/e11_v4_balanced_fullgrid_write.json`, and
  `/tmp/e11_v4_balanced_fullgrid_scorecard.json`.
- Full-grid priced performance (n=43 per horizon): heuristic fullgrid already
  becomes positive-rank because the universe broadens: 180d CRPS **27.10**, rank
  IC **+0.108**; 365d CRPS **32.80**, rank IC **+0.340**. Current rank-tilt
  improves CRPS to **25.12** / **30.43** and top-bottom spread to **+20.0pp** /
  **+26.8pp**, but gives back some rank IC versus heuristic.
- Balanced rank-tilt (`global=0.50`, `sector=0.50`, tilt 0.12/0.10) is the best
  current priced V4 candidate on the broad grid: 180d CRPS **24.79**, rank IC
  **+0.144**, sector-neutral **+0.231**, top-bottom spread **+20.0pp**; 365d
  CRPS **30.41**, rank IC **+0.302**, sector-neutral **+0.332**, top-bottom
  spread **+33.5pp**.
- Against strict Street low/mean/high overlap (n=24), balanced fullgrid beats
  Street CRPS by **11.8%** at 180d (24.22 vs 27.46) and **10.8%** at 365d
  (27.44 vs 30.77), and beats Street rank at both horizons (180d +0.344 vs
  +0.154; 365d +0.401 vs +0.275). It still trails Street p50 absolute error at
  180d/365d by 0.87pp/0.30pp on strict overlap.
- Against Street target-mean overlap (n=43), balanced fullgrid beats Street rank
  and economic spread at 365d (rank +0.302 vs +0.254; spread +33.5pp vs +27.5pp)
  while also reducing p50 error by 0.57pp. At 180d it beats Street rank
  (+0.144 vs +0.079) and nearly matches spread, but trails p50 error by 0.85pp
  and has lower coverage. Verdict: promote balanced fullgrid as the current
  priced V4 ship-dark candidate, but the next performance work should target
  p50 center calibration/coverage at 180d and preserve the V3 pod rank edge.

V4 180d center/width calibration checkpoint (2026-07-13):

- Added horizon-specific V4 packet calibration controls to
  `v4_packet_generator.py`: `center_shift_return` moves the authored scenario
  center and `width_mult` widens/narrows bear/bull scenario inputs before the
  deterministic valuation kernel prices the packet. Defaults are no-op, so prior
  V4 model versions remain reproducible.
- Extended `v4_rank_tilt_validation.py` with a zero-write / zero-LLM
  `center_width` candidate family. The sweep held the balanced rank bridge fixed
  (`global=0.50`, `sector=0.50`, tilt 0.12/0.10), varied only 180d center/width,
  and left 365d untouched. Artifact:
  `/tmp/e11_v4_center_width_validation.json`.
- Best fixed 180d candidate: `center=-0.02`, `width=1.75`. It improved 180d
  full-grid CRPS **24.79 → 23.51**, coverage **27.9% → 60.5%**, p50 error
  **16.99pp → 16.74pp**, and bias **+1.27pp → -0.87pp**, while leaving rank IC
  **+0.144**, sector-neutral **+0.231**, and top-bottom spread **+20.0pp**
  unchanged. LOO CRPS selection confirmed directionally: 180d CRPS **24.35** and
  coverage **48.8%** versus balanced base 24.79 / 27.9%.
- Wrote the frozen calibrated candidate
  `assumption_priced_targets_v4_street_pod_rank_tilt_balanced_calibrated_fullgrid:v1`
  with 86 rows total (43 cells × 180/365d), 0 errors. Artifact:
  `/tmp/e11_v4_balanced_calibrated_fullgrid_write.json`; scorecard:
  `/tmp/e11_v4_balanced_calibrated_fullgrid_scorecard.json`.
- Against strict Street spread overlap, calibrated fullgrid beats Street CRPS by
  **15.7%** at 180d (23.15 vs 27.46) and **10.8%** at 365d (unchanged 27.44 vs
  30.77), beats Street rank at both horizons, and improves 180d coverage to
  **45.8%** vs Street **29.2%**. It still trails Street p50 absolute error by
  **0.31pp** at 180d and **0.30pp** at 365d on strict overlap.
- Verdict: calibrated fullgrid is now the best priced V4 ship-dark candidate.
  The remaining gap is not distribution width; it is assumption quality and
  center accuracy, so the next step should begin real SOTA analyst-authored V4
  assumption packets rather than more bridge-only tuning.

V4 SOTA analyst-packet collector checkpoint (2026-07-13):

- Added `services/api/app/evals/v4_sota_analyst_packets.py`, the first executable
  collector for real analyst-authored V4 assumption packets. It keeps the
  calibrated V4 bridge intact as the benchmark and writes new ship-dark model
  versions only: `assumption_priced_targets_v4_sota_a1:v1`,
  `assumption_priced_targets_v4_sota_a2:v1`, and
  `assumption_priced_targets_v4_sota_blend:v1`.
- The collector uses two independent frontier seats resolved through the LLM
  registry/env overrides: A1 defaults to Anthropic deep
  (`claude-opus-4-8` in the current registry) and A2 defaults to OpenAI deep
  (`gpt-5.5`). Each call authors one packet covering both 180d and 365d so the
  full 43-cell pilot is 86 analyst calls, not 172.
- Inputs are point-in-time only: `xe_iter_context`, latest pre-anchor
  `sell_side_ratings`, quant briefing blind pack summary, and shared research
  substrate vintages/content. The command supports a Street-aware price-target
  mode by default for the sell-side-beating experiment and a `--price-blind`
  ablation.
- Output path is deterministic after the LLM packet: normalize the typed packet,
  validate via `v4_assumption_valuation.validate_assumption_packet`, price via
  `price_assumption_packet`, write `v4_assumption_packets`, and journal
  `forecast_ledger` price-quantile rows. The blend is an equal-weight
  quantile-space A1/A2 blend, explicitly audited as its own model version.
- Guardrails: default CLI is zero-LLM dry-run using deterministic stub packets;
  paid calls require `--run-llm --yes`. The collector reports per-cell list-price
  cost estimates, refuses paid LLM calls without explicit confirmation, supports
  `--progress-path`, and provider SDK calls now have an explicit
  `LLM_PROVIDER_TIMEOUT_SECONDS` timeout (default 120s) so a stalled frontier
  call cannot silently hold the batch forever. Write-mode runs also skip cells
  whose A1/A2/blend ledger rows already exist, so paid smoke cells and retries do
  not re-spend unless `--no-skip-existing` is set.
- Cost envelope for the 43-cell pilot, official-list-price estimate excluding
  prompt-cache/batch discounts: lean ≈ **$13** with retries, base ≈ **$24**, heavy
  ≈ **$40–60** depending on output length and whether Anthropic Fable-class is
  substituted for Opus-class.
- Focused tests added in `services/api/tests/test_v4_sota_analyst_packets.py`;
  V4 focused suite is green:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py tests/test_openai_llm_config.py -q`
  → **30 passed**.
- Next operational step: run a Fly dry-run on the production PIT cache to confirm
  the 43 overlap cells are present, review the estimated prompt cost, then launch
  the paid `--run-llm --yes` pilot and score A1/A2/blend against calibrated V4,
  Street spread, Street target mean, and V3 rank overlays.

V4 SOTA hybrid validation checkpoint (2026-07-13):

- Added `services/api/app/evals/v4_sota_hybrid_validation.py`, a zero-LLM
  validator that reads already-journaled calibrated V4 + SOTA A1/A2/blend rows,
  creates hybrid distributions in memory, scores fixed and leave-one-anchor-out
  candidates through `model_scorecard.py`, and can journal one frozen ship-dark
  candidate only with `--yes`.
- Candidate mechanics: p50 center can move part/all of the way from calibrated
  V4 toward A1/A2/blend; p10/p90 tail width can remain calibrated or come from
  the SOTA source, with small width multipliers. Split candidates allow 180d to
  use A1/blend center while 365d uses A1/A2/blend center independently.
- Default write target:
  `assumption_priced_targets_v4_sota_calibrated_hybrid:v1`. This is intentionally
  a deterministic calibration layer over cached SOTA packets, not a new LLM
  collect.
- Focused tests are green:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py tests/test_openai_llm_config.py -q`
  → **33 passed**.
- Next operational step: deploy the harness, run production validation on the
  43-cell overlap, inspect the fixed-vs-LOO winner, write the frozen hybrid only
  if it clears calibrated V4 and Street acceptance bars, then score it in the
  unified scorecard.

V4 SOTA hybrid LOO + 365-only checkpoint (2026-07-13):

- Optimized `v4_sota_hybrid_validation.py` so fixed/LOO scoring reuses cached
  metric rows instead of re-running the full scorecard per candidate/fold.
  Focused suite stayed green:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  → **31 passed**. Deployed to Fly and ran:
  `/tmp/e11_v4_sota_hybrid_validation_fast.json`.
- Full default candidate grid expanded to **289** candidates. Fixed-grid winner
  was `same_a1_cw1.00_wsource_m1.10`, but LOO exposed the overfit risk:
  365d still improved versus calibrated V4, while 180d gave back CRPS and had
  unstable rank depending on the objective. Calibrated V4 baseline was
  180d CRPS **23.51**, abs p50 **16.74pp**, rank IC **0.144**; 365d CRPS
  **30.41**, abs p50 **23.34pp**, rank IC **0.302**. LOO CRPS-selection read:
  180d CRPS **24.11**, abs p50 **14.80pp**, rank IC **0.113**; 365d CRPS
  **28.21**, abs p50 **19.72pp**, rank IC **0.406**. Verdict: SOTA center is
  robustly useful at 365d, but 180d is not LOO-safe enough for a broad
  all-horizon promotion.
- Added a conservative 365-only candidate family that leaves 180d exactly equal
  to calibrated V4 and applies SOTA only to 365d. The best ship-dark candidate
  is `only365_blend1.00_wsource_m0.90`, journaled as
  `assumption_priced_targets_v4_sota_365_hybrid:v1` with **86 rows written**,
  **0 skips**, and **0 new LLM calls**.
- Formal scorecard:

| Horizon | Model | CRPS | Abs p50 error | Coverage | Rank IC | Sector-neutral IC | Top-bottom spread |
|---:|---|---:|---:|---:|---:|---:|---:|
| 180d | calibrated V4 | 23.51 | 16.74pp | 0.605 | 0.144 | 0.231 | 0.200 |
| 180d | SOTA 365-only hybrid | 23.51 | 16.74pp | 0.605 | 0.144 | 0.231 | 0.200 |
| 365d | calibrated V4 | 30.41 | 23.34pp | 0.326 | 0.302 | 0.332 | 0.335 |
| 365d | SOTA 365-only hybrid | 27.22 | 19.44pp | 0.628 | 0.401 | 0.265 | 0.318 |

- Street overlap: at 365d on strict Street-spread overlap, SOTA 365-only hybrid
  scored CRPS **27.65** vs Street **30.77**, abs p50 **21.91pp** vs Street
  **22.54pp**, rank IC **0.497** vs Street **0.275**. On Street-mean overlap
  it scored abs p50 **19.44pp** vs Street **23.91pp** and rank IC **0.401** vs
  Street **0.254**. 180d is unchanged from calibrated V4 by design.
- Decision: current priced ship-dark champion should be
  `assumption_priced_targets_v4_sota_365_hybrid:v1`. Do not promote the
  all-horizon SOTA hybrid except as an eval artifact; its fixed-grid 180d
  improvement is not LOO-safe. Next paid work should broaden SOTA collection so
  we can validate 365d stability across more anchors/sectors and separately
  repair 180d center translation.

V4 SOTA 2025 expansion + corrected LOO checkpoint (2026-07-13):

- Ran the next paid expansion on the 2025-01-02 anchor after confirming that
  2019/2020/2021 have no eligible cells under the current PIT sell-side gate.
  The 2025 collect completed cleanly: **27 eligible cells**, **54 LLM calls**,
  **162 ledger rows**, **0 invalid**, **0 errors**, estimated list cost
  **$4.26**. Three names were skipped because the PIT sell-side target input was
  missing (`AMD`, `GOOGL`, `MU`).
- Backfilled the calibrated V4 baseline on the same 2025 cells, then reran the
  SOTA hybrid validator on the corrected **2022-2025 / 70-cell per horizon**
  panel. Source counts are now aligned at **140 rows each** for calibrated V4,
  SOTA A1, SOTA A2, and SOTA blend. Artifact:
  `/tmp/e11_v4_sota_hybrid_validation_4anchor_v2.json`.
- Corrected LOO read: CRPS-selected LOO now improves both horizons versus the
  calibrated V4 baseline, rather than only 365d. At 180d, calibrated V4 scored
  CRPS **26.98**, abs p50 **16.72pp**, rank IC **0.115**; LOO selection scored
  CRPS **25.46**, abs p50 **14.44pp**, rank IC **0.166**. At 365d, calibrated
  V4 scored CRPS **39.16**, abs p50 **25.91pp**, rank IC **0.194**; LOO
  selection scored CRPS **32.70**, abs p50 **21.29pp**, rank IC **0.298**.
  Caveat: 365d sector-neutral IC falls from **0.255** to **0.212**, so the
  signal is stronger in pooled rank/price metrics than in sector-neutral rank.
- Wrote the best fixed all-horizon candidate,
  `same_a1_cw1.00_wsource_m1.10`, as
  `assumption_priced_targets_v4_sota_a1_full_hybrid:v1` with **140 rows
  written** and **0 skips**. Also extended the conservative 365-only hybrid to
  the same 4-anchor panel; it wrote **54 new rows** and skipped the existing 86.
- Formal scorecard on 2022/2023/2024/2025 anchors:

| Horizon | Model | CRPS | Abs p50 error | Coverage | Rank IC | Sector-neutral IC | Top-bottom spread |
|---:|---|---:|---:|---:|---:|---:|---:|
| 180d | calibrated V4 | 26.98 | 16.72pp | 0.614 | 0.115 | 0.162 | 0.152 |
| 180d | SOTA 365-only hybrid | 26.98 | 16.72pp | 0.614 | 0.115 | 0.162 | 0.152 |
| 180d | SOTA A1 full hybrid | 23.49 | 13.06pp | 0.714 | 0.216 | 0.296 | 0.202 |
| 365d | calibrated V4 | 39.16 | 25.91pp | 0.286 | 0.194 | 0.255 | 0.210 |
| 365d | SOTA 365-only hybrid | 32.62 | 21.29pp | 0.600 | 0.298 | 0.212 | 0.230 |
| 365d | SOTA A1 full hybrid | 32.61 | 21.10pp | 0.671 | 0.326 | 0.149 | 0.167 |

- Street comparison: on strict individual-Street overlap at 180d (35 cells),
  SOTA A1 full hybrid beats Street on CRPS (**23.95** vs **28.40**), abs p50
  (**14.90pp** vs **16.11pp**), coverage (**0.629** vs **0.229**), and rank IC
  (**0.351** vs **0.111**). At 365d, the 365-only/blend family beats Street on
  CRPS (**33.69-33.73** vs **36.19**), abs p50 (**23.44pp** vs **23.79pp**),
  coverage (**0.571-0.600** vs **0.400**), and rank IC (**0.314** vs **0.183**).
  SOTA A1 full hybrid has better 365d CRPS than Street (**34.70** vs **36.19**)
  but worse abs p50 by a small amount on the strict overlap (**24.19pp** vs
  **23.79pp**).
- Updated decision: the corrected panel supports the SOTA assumption layer at
  both horizons. Current eval/ship-dark priced champion is
  `assumption_priced_targets_v4_sota_a1_full_hybrid:v1`; keep
  `assumption_priced_targets_v4_sota_365_hybrid:v1` as the conservative fallback
  for 365d because its blend source has stronger 365d top-bottom spread and
  sector-neutral balance. Next step is not another width squeeze; it is broader
  SOTA coverage plus a better deterministic valuation stack/comps bridge so A1's
  stronger assumptions translate into sector-neutral price edge.

V4 method-aware DCF/comps bridge checkpoint (2026-07-13):

- Implemented an opt-in method-aware pricing replay in
  `v4_assumption_valuation.price_assumption_packet`: existing rows remain
  byte-meaningful by default, but validators can now set `prefer_method_prices`
  and pass deterministic method-weight overrides. Added
  `v4_method_bridge_validation.py`, which replays cached SOTA A1/A2 packets from
  `v4_assumption_packets`, tests DCF/comps/street/scenario method policies, and
  scores fixed + LOO candidates with **0 new LLM calls**. Focused V4 suite:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_method_bridge_validation.py tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  → **34 passed**. Deployed to Fly and ran
  `/tmp/e11_v4_method_bridge_validation.json`.
- Method coverage was sufficient for a real read rather than a fallback-only
  artifact. Across the 2022-2025 panel, A1 scenario-level `price_by_method`
  coverage was about **67% / 81%** at 180d/365d; A2 was about **78% / 85%**.
- Best fixed candidate was `a1_dcf_comps_cw1.00_wmethod_m1.10`. Versus
  calibrated V4: 180d CRPS **23.14**, abs p50 **12.78pp**, coverage **0.743**,
  rank IC **0.239**, sector-neutral IC **0.358**; 365d CRPS **32.88**, abs p50
  **21.03pp**, coverage **0.686**, rank IC **0.349**, sector-neutral IC
  **0.208**. This improves the fixed A1 full hybrid at 180d and improves 365d
  rank/SN versus A1 full, but gives back a little 365d CRPS.
- LOO did **not** clear the promotion bar. CRPS-selected LOO scored 180d CRPS
  **25.20**, abs p50 **12.96pp**, rank IC **0.090**; 365d CRPS **33.68**, abs
  p50 **21.23pp**, rank IC **0.298**. P50-selected LOO was attractive at 180d
  (CRPS **23.93**, abs p50 **12.80pp**, rank IC **0.250**) but weak at 365d
  (CRPS **35.06**). Rank-selected LOO was unstable. Decision: do **not** promote
  the method bridge yet; treat it as evidence that method-separated DCF/comps
  assumptions contain useful signal, but the selector/valuation bridge needs a
  simpler pre-registered rule and real PIT comps/fundamental anchors before it
  can replace the A1 full-hybrid champion.

V4 PIT fundamental-anchor bridge checkpoint (2026-07-13):

- Implemented `v4_fundamental_anchor_validation.py`, a zero-LLM validator that
  builds deterministic PIT valuation anchors from `company_facts` +
  `market_price_daily` when historical `comps_analysis` is unavailable. It uses
  filed fundamentals only (`filed <= anchor`), anchor-date prices only, sector
  peer medians where there are enough peers, and global peer medians otherwise.
  It tests DCF, EV/Sales, EV/EBITDA, and blended fundamental anchors against the
  cached SOTA A1/blend price distributions. Focused suite:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_fundamental_anchor_validation.py tests/test_v4_method_bridge_validation.py tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  → **37 passed**. Deployed to Fly and ran
  `/tmp/e11_v4_fundamental_anchor_validation_guarded.json`.
- Coverage was complete enough to evaluate: **70/70** cells had a fundamental
  snapshot, **68/70** had fundamental-comps anchors after sanity filters,
  **63/70** had DCF anchors, and **70/70** had a fundamental blend. Historical
  `comps_analysis` and `consensus_estimates` coverage remains **0** for the
  2022-2025 anchors, so this is a synthetic PIT peer-multiple bridge built from
  facts + prices, not the live comps table.
- First unguarded run exposed XBRL share-unit outliers (for example COP
  producing impossible peer-comps prices). Added conservative guards: tiny
  share counts are treated as millions for this large-cap panel, and anchor fair
  values outside **0.05x-5.0x** spot are rejected before scoring.
- Guarded result: no promotion. Best fixed candidate remained
  `calibrated_passthrough`. The top non-baseline
  (`blend_fundamental_blend_sw0.50_fw0.25_wsota`) scored 180d CRPS **28.14**,
  abs p50 **15.65pp**, rank IC **−0.058**; 365d CRPS **42.77**, abs p50
  **26.37pp**, rank IC **0.051**. CRPS-selected LOO mostly selected calibrated
  and still worsened 180d (CRPS **30.79**, rank IC **0.008**) while leaving 365d
  unchanged. P50/rank-selected LOO were worse.
- Decision: do **not** use naive PIT fundamental DCF/comps anchors as a price
  bridge. They are useful as diagnostics and guardrails, but the current
  cross-sectional peer-multiple construction is too noisy/stale for 180-365d
  forecasts. Next deterministic-engine work should be a proper Street-style
  operating model bridge: forecast revenue/EPS/FCF paths from SOTA assumptions,
  apply sector-specific valuation formulas and multiple-change assumptions, and
  score those paths directly instead of blending raw historical peer multiples
  into price targets.

V4 operating-model bridge checkpoint (2026-07-13):

- Implemented `v4_operating_model_bridge.py`, a zero-LLM replay that prices
  cached SOTA A1/A2 assumption packets through a deterministic operating model
  instead of trusting the analysts' authored price targets. The bridge loads PIT
  fundamentals from `company_facts` + `market_price_daily`, projects
  revenue/EPS/FCF/EBITDA by scenario from packet drivers, prices each scenario
  through DCF, EPS multiple, EV/EBITDA, and EV/Sales methods, then sweeps
  sector-rule, native-method, balanced, DCF+comps, and single-method policies
  against the calibrated V4 and Street scorecard baselines. Focused suite:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_operating_model_bridge.py tests/test_v4_fundamental_anchor_validation.py tests/test_v4_method_bridge_validation.py tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  -> **39 passed**. Deployed to Fly and ran
  `/tmp/e11_v4_operating_bridge_validation.json`.
- Coverage: **70/70** cells had operating snapshots; cached packet coverage was
  **140/140** for A1 and **140/140** for A2. Operating quantile coverage was
  high but not complete: most blended/sector/native/DCF+comps policies priced
  **136/140** rows, DCF-only/EV-only roughly **133-134/140**, and EPS-only
  **128/140**.
- Result: no promotion. The best fixed candidate remained
  `calibrated_passthrough`: 180d CRPS **26.98**, abs p50 **16.72pp**, coverage
  **0.614**, rank IC **0.115**, SN IC **0.162**; 365d CRPS **39.16**, abs p50
  **25.91pp**, coverage **0.286**, rank IC **0.194**, SN IC **0.255**. The top
  non-baseline by objective was
  `same_a1_dcf_comps_cw0.25_wcalibrated_m1.10`, but it still worsened CRPS:
  180d CRPS **28.65**, abs p50 **15.60pp**, rank IC **0.109**; 365d CRPS
  **40.01**, abs p50 **25.47pp**, rank IC **0.197**.
- LOO validation also failed: CRPS-selected LOO scored 180d CRPS **28.84**,
  rank IC **0.062** and left 365d at calibrated; p50-selected LOO improved 180d
  p50 error to **15.84pp** but worsened CRPS to **29.25** and damaged 365d;
  rank-selected LOO was unstable and materially worse.
- Decision: do **not** promote this first operating-model bridge. It confirms
  that SOTA assumption packets are rich enough to drive a deterministic model,
  but naive terminal multiple/DCF translation still loses too much distribution
  quality. Next work should diagnose the translation layer cell-by-cell:
  compare operating-model method prices vs analyst-authored method prices,
  realized outcomes, Street targets, and calibrated V4 centers to learn which
  assumptions or sector formulas are mis-scaled before collecting any new LLM
  packets.

V4 operating translation diagnostic checkpoint (2026-07-14):

- Implemented `v4_operating_bridge_diagnostics.py`, a zero-LLM cell-level
  diagnostic that compares calibrated V4, analyst-authored packet centers,
  analyst-authored method-aware centers, deterministic operating-model centers,
  sell-side targets, and realized outcomes. It groups errors by
  source/policy/horizon, sector/horizon, anchor/horizon, and operating method,
  and emits top error cells. Focused suite:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_operating_model_bridge.py tests/test_v4_fundamental_anchor_validation.py tests/test_v4_method_bridge_validation.py tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  -> **40 passed**. Deployed to Fly and ran
  `/tmp/e11_v4_operating_bridge_diagnostics.json`.
- Diagnostic coverage: **70/70** operating snapshots, **140/140** A1 packets,
  **140/140** A2 packets, **1,088** source/policy diagnostic rows, and **4,236**
  operating-method rows. Raw operating distributions had effectively **0**
  P10-P90 coverage in the tested policies, confirming that the uncalibrated
  operating bridge is not yet a usable distribution, even when its center has
  pockets of signal.
- Failure pattern: EV/EBITDA is the least bad operating method (180d A1 abs
  error **30.0pp**, 365d A1 abs error **32.8pp**), while DCF and EPS are
  systematically too bearish and EV/Sales creates extreme bullish outliers.
  Example top errors were NFLX 2025-01-02, where operating EV/Sales/sector-rule
  translation implied **+250% to +288%** returns versus realized 180d **+45.9%**
  and 365d **+2.6%**, and INTC 2025-01-02 where DCF/comps translation implied
  roughly **−83%** versus realized 365d **+94.8%**. Sector diagnostics show
  Communication Services and Technology dominate the worst error buckets.
- Added the diagnostic-driven EV/EBITDA candidate family to the standard
  `v4_operating_model_bridge.py` sweep: small calibrated-width EV/EBITDA tilts
  across A1/A2, including 365-only variants. Expanded standard Fly validation
  ran as `/tmp/e11_v4_operating_bridge_validation_v2.json` with **387**
  candidates.
- Result: still no promotion. Best fixed candidate became
  `only365_ev_ebitda_a1_cw0.35_m1.10`: 180d CRPS **27.45**, abs p50
  **16.40pp**, coverage **0.642**, rank IC **0.150**; 365d CRPS **39.61**, abs
  p50 **24.54pp**, coverage **0.433**, rank IC **0.349**. This is an
  interesting 365d rank/p50 improvement versus calibrated, but it worsens CRPS,
  sector-neutral IC, and top-bottom spread. LOO failed: CRPS-selected LOO scored
  180d CRPS **29.10** and 365d CRPS **41.10**, both worse than calibrated.
- Decision: keep EV/EBITDA tilt as a research candidate, not a shipped price
  bridge. Next highest-impact work is not more generic blending; it is
  formula-level repair: hard cap/sector-condition EV/Sales, separate high-growth
  subscription names from generic Communication Services, replace naive
  perpetual FCF DCF with a staged 5-year DCF, and compare those repaired method
  prices against analyst-authored method prices before another full validation.

V4 repaired operating-formula checkpoint (2026-07-14):

- Implemented the first formula-level repair pass in
  `v4_operating_model_bridge.py`: `dcf_staged`, `ev_sales_repaired`,
  `repaired_sector_rules`, `repaired_dcf_comps`, and `repaired_balanced`.
  The EV/Sales repair caps method-implied upside by sector and growth/FCF
  quality, while staged DCF replaces the naive perpetual FCF shortcut with a
  5-year convergence path. The companion diagnostic now reports these repaired
  methods. Focused suite:
  `PYTHONPATH=. .venv/bin/python -m pytest tests/test_v4_operating_model_bridge.py tests/test_v4_fundamental_anchor_validation.py tests/test_v4_method_bridge_validation.py tests/test_v4_sota_hybrid_validation.py tests/test_v4_sota_analyst_packets.py tests/test_v4_assumption_valuation.py tests/test_v4_packet_generator.py tests/test_v4_rank_tilt_validation.py tests/test_model_scorecard.py -q`
  -> **41 passed**. Deployed to Fly and ran
  `/tmp/e11_v4_operating_bridge_repaired_validation.json` plus
  `/tmp/e11_v4_operating_bridge_repaired_diagnostics.json`.
- Validation coverage: **70/70** operating snapshots; **140/140** cached A1
  packets, **140/140** cached A2 packets, **140/140** blend rows, and **140/140**
  calibrated rows. The repaired sweep scored **691** candidates with **0 new LLM
  calls**.
- Mechanical repair result: staged DCF materially improved raw DCF error, and
  capped EV/Sales reduced the worst EV/Sales explosion. For A1, 180d DCF mean
  absolute error fell from **38.2pp** to staged DCF **27.7pp**; 365d fell from
  **45.0pp** to **32.9pp**. A1 EV/Sales mean absolute error fell from
  **62.8pp** to repaired EV/Sales **47.8pp** at 180d and from **66.2pp** to
  **48.5pp** at 365d. The repair is real, but EV/Sales remains weak and some
  DCF/comps blends still produce large NFLX 2025 outliers.
- Full validation result: still **no promotion**. The best fixed objective
  remained the prior research candidate
  `only365_ev_ebitda_a1_cw0.35_m1.10`: 180d CRPS **27.45**, abs p50
  **16.40pp**, coverage **0.642**, rank IC **0.150**, SN IC **-0.073**; 365d
  CRPS **39.61**, abs p50 **24.54pp**, coverage **0.433**, rank IC **0.349**,
  SN IC **0.194**. Calibrated V4 remains the CRPS/SN baseline: 180d CRPS
  **26.98**, rank IC **0.115**, SN IC **0.162**; 365d CRPS **39.16**, rank IC
  **0.194**, SN IC **0.255**.
- LOO validation did not clear. CRPS-selected LOO scored 180d CRPS **28.66**,
  abs p50 **16.51pp**, coverage **0.574**, rank IC **0.086**, SN IC **-0.088**;
  365d CRPS **41.03**, abs p50 **25.93pp**, coverage **0.388**, rank IC
  **0.197**, SN IC **0.038**. P50-selected LOO improved p50/rank in places
  (365d rank IC **0.285**) but worsened CRPS to **41.93**. Rank-selected LOO
  was unstable.
- Decision: keep the repaired formulas as diagnostics and guardrails, not as a
  shipped price bridge. The next highest-impact step is to upgrade the packet
  schema and deterministic engines together: ask SOTA analysts for explicit
  5-year revenue/margin/FCF paths, terminal multiple assumptions, method choice,
  and model-specific guardrail flags; then price those richer packets through
  sector-specific engines rather than inferring full operating models from a few
  coarse assumption deltas.

Champion + un-journaled research state (2026-07-14):

- Best-measured priced model remains `assumption_priced_targets_v4_sota_a1_full_hybrid:v1`
  (`same_a1_cw1.00_wsource_m1.10`): on the corrected 4-anchor / 140-row panel it beats
  calibrated V4 on CRPS/abs-p50/coverage/pooled-rank at BOTH horizons and is LOO-stable
  on pooled metrics; its ONE weakness is 365d sector-neutral IC (**0.149** vs calibrated
  V4 **0.255**) and, coupled to it, 365d top-bottom spread (**0.167**). Ship-dark: rows
  persisted, wired to no read path.
- Three post-`cbbd39e6` commits were NOT previously journaled: schema v2 (authored 5yr
  revenue/margin/FCF paths + terminal multiple), schema v3 (segment sum-of-parts on real
  SEC reportable-segment financials), and `rank_center_overlay_validation.py`. The schema
  v2/v3 packet plumbing is built + unit-tested but has NO validation run (needs a paid
  A1 re-collect). The rank-center overlay targets the production expectations_engine (a
  weaker, separate line) — its technique (proxy-conditioned center shift, calibrated width
  preserved) is redirected onto the champion below.

V4 champion sector-neutral repair — Workstream A checkpoint (2026-07-14):

- New zero-LLM harness `services/api/app/evals/v4_sota_sector_neutral_repair.py`
  (+ `tests/test_v4_sota_sector_neutral_repair.py`, and the missing
  `tests/test_rank_center_overlay_validation.py`). Focused suite green: **11 passed**;
  broader V4 + scorecard group **52 passed**. Ran read-only on the Fly worker against the
  cached 4-anchor / 140-row panel: `/tmp/e11_v4_sn_repair.json` (140 cells, 30 candidates,
  **0 LLM calls**).
- Phase 0 diagnosis (why 365d SN is weak): `model_scorecard._sector_neutral_ic` demeans
  implied return WITHIN (anchor, sector), so SN-IC is invariant to any per-sector center
  shift — the weakness is a WITHIN-sector ordering problem. At 365d, A1's within-sector IC
  is the WEAKEST of all four sources (**0.118**) while its pooled IC is the STRONGEST
  (0.228): 57.5% of A1's 365d signal variance is cross-sector. Donatable within-sector IC
  at 365d: **a2 0.232**, blend 0.208, calibrated 0.172 — all beat A1. (At 180d A1's
  within-sector IC is already strong at 0.265, so the repair is 365-only.)
- Repair (harness-side, engine untouched): publish A1's sector-level center but blend the
  within-sector residual toward a donor —
  `implied = sector_mean_a1 + [λ·resid_a1 + (1−λ)·resid_donor]`; λ=1 reproduces the champion.
  A1 tail width preserved (width is Workstream B). Applied 365-only; 180d stays champion.
- Result — the repair lifts 365d within-sector rank AND tail spread with no CRPS/coverage
  cost. Two winners (365d, fixed):

| 365d candidate | CRPS | abs p50 | Cov | Pooled IC | SN-IC | Top-bottom spread |
|---|---:|---:|---:|---:|---:|---:|
| champion_a1_full | 32.61 | 21.10 | 0.671 | 0.326 | 0.149 | 0.167 |
| snrepair_blend_l0.25_365only | 32.49 | 21.15 | 0.671 | 0.328 | 0.238 | 0.230 |
| snrepair_a2_l0.00_365only (SN-max) | 32.46 | 21.29 | 0.671 | 0.268 | 0.299 | 0.135 |

- `blend_l0.25_365only` is a **strict Pareto improvement** over the champion: SN-IC
  0.149→0.238, spread 0.167→0.230, CRPS 32.61→32.49, pooled 0.326→0.328, coverage/abs-p50
  flat, 180d untouched. `a2_l0.00_365only` maxes SN-IC to **0.299** (past calibrated V4's
  0.255, doubling the champion) but trades pooled rank + spread.
- LOO gate (SN-objective, leave-one-anchor-out): the **same a2/λ=0 family is selected on
  all 4 folds** and the gains hold OUT OF SAMPLE — held-out 365d SN-IC **0.299**
  (vs champion 0.149), CRPS **32.46** (not worse), coverage 0.671. Direction is robust.
  Caveat surfaced: one fold picked the "both" variant, dragging held-out 180d SN 0.296→0.20
  — so the repair must be 365-only (180d is already strong and should not be touched).
- Decision: new ship-dark research champion = **`snrepair_blend_l0.25_365only`** (strict
  dominance) with `snrepair_a2_l0.00_365only` as the SN-max variant. W1 (within-sector) and
  W2 (tail spread) are closed cheaply and LOO-stably, so the PAID schema-v2 Phase E is
  DEPRIORITIZED (the cheap overlay already clears the SN gate). Next: Workstream B (width /
  tail calibration, targets coverage 0.671→nominal) then C (ensemble) then D (falsification:
  add leave-one-SECTOR-out) — all zero-LLM.

V4 champion width/tail calibration — Workstream B checkpoint (2026-07-14):

- New zero-LLM harness `services/api/app/evals/v4_sota_width_calibration.py`
  (+ `tests/test_v4_sota_width_calibration.py`, 4 tests). It rebuilds the A-repaired center
  (`snrepair_blend_l0.25_365only`) and sweeps per-horizon ASYMMETRIC tail-width transforms.
  Because widening moves only p10/p90, SN-IC / pooled rank / abs-p50 are invariant
  (verified) — B composes cleanly on A. Ran read-only on the Fly worker:
  `/tmp/e11_v4_width_cal.json` (full grid) + `/tmp/e11_v4_width_upside.json` (restricted
  family), 140 cells, 0 LLM.
- Finding: the A-repaired tails are too NARROW — coverage 0.671 at 365d, 0.714 at 180d
  (nominal 0.80). The full grid's coverage-weighted objective overfit into downside widening
  (held-out 365d CRPS regressed to 32.65). Restricting to the physically motivated lever —
  the 365d UPSIDE tail only, downside + 180d fixed at 1.10 — gives a monotonic, robust
  response: R 1.10 -> 1.70 -> 1.85 lifts coverage 0.671 -> 0.757 -> 0.771 while CRPS improves
  32.49 -> 32.18 -> 32.20.
- Interpretation: A1's 365d fair-value center is UPSIDE-CONSERVATIVE — realized 1-year
  winners overshoot A1's p90 more than losers undershoot its p10 — so the right tail needs
  ~1.85x A1's stated width while the downside is already well-calibrated.
- LOO gate (upside family, leave-one-anchor-out): all 4 folds select R1.85; held-out 365d
  CRPS 32.20 (vs base 32.49, BETTER) and coverage 0.771 (vs 0.671); 180d + all rank metrics
  unchanged. Clears the gate. Residual: 0.771 still shy of 0.80 — last points need a slight
  downside widen (costs CRPS) or a center de-bias, deferred to Workstream C.
- Combined A+B ship-dark research champion vs the original priced champion (365d): SN-IC
  0.149 -> 0.238, top-bottom spread 0.167 -> 0.230, coverage 0.671 -> 0.771, CRPS 32.61 ->
  32.20, pooled rank 0.326 -> 0.328, abs-p50 ~flat; 180d unchanged. Three champion
  weaknesses (W1 within-sector rank, W2 tail spread, W5 coverage/width) closed, zero-LLM,
  all LOO-validated.

V4 conditional width from analyst disagreement — Workstream C checkpoint (FALSIFIED, 2026-07-14):

- New zero-LLM harness `services/api/app/evals/v4_sota_conditional_width.py` (+ test, 5
  cases). Hypothesis: when the analyst seats disagree (A1 vs A2, A1 vs blend, or the 4-source
  spread) the cell is more uncertain, so a per-cell width conditioner should beat B's global
  width. Composes on A+B; width-only so rank/SN-IC invariant. Ran read-only on the Fly worker
  (`/tmp/e11_v4_cond_width.json`, 140 cells, 0 LLM).
- Phase 0 REJECTS the premise: disagreement does NOT predict the A+B center's realized
  absolute error. Spearman(disagreement, |error|) at 365d = **0.004** (a1_a2) / 0.049
  (spread4); at 180d = -0.032 / -0.274 (sign-flipped, i.e. noise). A2 is a correlated
  frontier model echoing A1 under the same prompt, so seat disagreement carries almost no
  independent uncertainty signal on this panel.
- Result: every kappa>0 candidate scores WORSE on CRPS+coverage; leave-one-anchor-out selects
  kappa=0 (no conditioning) on all 4 folds — held-out metrics identical to the A+B champion.
  The LOO gate correctly rejected the idea rather than letting it overfit. Kept the harness +
  the negative result as a documented dead end; the A+B global width stands.
- Implication: the residual upside-conservatism B surfaced is a CENTER-bias story, not a
  width story, and there is no cheap zero-LLM overlay for it (a conditional upside center
  de-bias is really a momentum/growth signal = paid schema territory). So the overlay lane
  is exhausted at A+B. Next is Workstream D — falsify/robustify the A+B champion
  (leave-one-SECTOR-out + subsample stability + sector-neutral panel/Street baseline) before
  any paid center work.

V4 A+B champion falsification — Workstream D checkpoint (PASSES, 2026-07-14):

- New zero-LLM harness `services/api/app/evals/v4_sota_robustness.py` (+ test, 4 cases).
  Compares the ORIGINAL priced champion (A1 full, 1.10 width), the A+B champion (A repaired
  center + B 365d upside 1.85), and Street (sell-side target spread) on the cached 140-row
  panel, sliced per-anchor, leave-one-SECTOR-out, and per-sector within-IC. Ran read-only on
  the Fly worker (`/tmp/e11_v4_robustness.json`, 0 LLM).
- Overall 365d confirmed: A+B SN-IC 0.238 vs original 0.149; CRPS 32.20 vs 32.61; coverage
  0.771 vs 0.671; pooled rank ~flat. A+B beats Street at the sector-neutral level decisively
  (SN-IC 0.238 vs Street 0.019; CRPS 32.20 vs 36.19; coverage 0.771 vs 0.40) — the meaningful
  "better within-sector stock-picking than the consensus baseline" claim.
- Leave-one-SECTOR-out: **7/7 sector drops keep A+B > original on SN-IC** (delta +0.017 to
  +0.276) — the gain is NOT a one-sector artifact. Largest per-sector contributions: Energy
  (within-IC 0.20->0.75) and Consumer Defensive (0.50->1.00).
- Per-anchor: CRPS AND coverage improve in ALL 4 anchors; SN-IC improves in 3/4 (2022
  -0.117->0.167, 2023 0.379->0.467, 2025 0.002->0.06) with a modest give-back in 2024
  (0.333->0.257, a year where A1's within-sector rank was already strong; n=18, within
  small-panel noise). Not a single-anchor artifact.
- Honest caveats: the SN gain is anchor-heterogeneous and concentrated in a few sectors;
  Technology / Industrials / Consumer Cyclical have poor within-sector rank for BOTH models
  (a genuine hard-sector limitation); the panel is still 30 large-caps.
- VERDICT: A+B is robust enough to GREENLIGHT the scoped paid schema-v2 pilot. Re-scoped
  target for that pilot (now doubly motivated): use explicit authored 5yr operating paths to
  (a) de-bias A1's upside-conservative center [the B residual, coverage caps at 0.771] and
  (b) add within-sector discrimination in the hard sectors where BOTH models rank poorly
  [Tech/Industrials/Consumer Cyclical]. Keep it a 10-15 cell pilot in those sectors before
  any grid recollect; the broader-universe generalization test comes free with the collect.

V4 schema-v2 pilot — READY TO RUN (awaiting spend go, 2026-07-14):

- Verified the premise: 140/154 cached A1 packets are schema-v1 (no authored `revenue_path`),
  so a v2 recollect is a clean paired comparison.
- Scope: the 13 hard-sector names (Tech AAPL/AMAT/AVGO/CRM/INTC/MSFT/NOW/NVDA, Consumer
  Cyclical AMZN/COST/HD, Industrials CAT/DE) at anchor 2023-01-03 (strong 2023 dispersion =
  the sharpest test of A1's upside-conservatism + within-sector Tech discrimination). Dry-run
  cost = **$0.68** (A1=claude-opus-4-8, A2=gpt-5.5).
- Enabling change (additive, tested): `v4_sota_analyst_packets.py` gains `--variant-tag` so
  the v2 collect writes a DISTINCT lineage (`assumption_priced_targets_v4_sota_a1_schema2:v1`)
  instead of clobbering the cached v1 baseline. Paired comparator
  `v4_sota_schema_pilot_compare.py` (+ tests) reports per-sector within-IC and the upside miss
  rate (realized > p90) / winner signed error, v1 vs v2.
- Run when greenlit:
  `python -m app.evals.v4_sota_analyst_packets --symbols AAPL,AMAT,AMZN,AVGO,CAT,COST,CRM,DE,HD,INTC,MSFT,NOW,NVDA --anchors 2023-01-03 --horizons 180,365 --variant-tag schema2 --no-skip-existing --run-llm --yes`
  then `python -m app.evals.v4_sota_schema_pilot_compare --symbols <same> --anchors 2023-01-03`.
- Acceptance gate: promote the schema-v2 path only if v2 lifts hard-sector within-sector IC
  AND cuts the upside miss rate without hurting CRPS; otherwise the A+B champion stands and
  the paid lever is closed too.

V4 schema-v2 pilot — RAN, FAILS THE GATE (2026-07-14):

- Executed the paid pilot (~$0.7 total, A1=claude-opus-4-8; the A2/gpt-5.5 seat was dead all
  run — OpenAI 429 "exceeded quota" — so this is A1-only, no ensemble). First anchor 2023-01-03
  was a mis-pick (its eligible v1 panel is Energy/Healthcare/Staples; the 8 Tech names aren't
  cached there). Re-scoped to **2025-01-02**, the only anchor with all 13 hard-sector names.
  Collected 13/13 A1 schema-v2 cells; all v2 packets DID carry authored `revenue_path` (the
  schema-v2 machinery works). Wrote a distinct lineage `..._a1_schema2:v1` via `--variant-tag`,
  baseline preserved. Comparator artifacts `/tmp/s2_compare.json` + `/tmp/s2_pooled.json`.
- Result (pooled 2023+2025, 34 cells; read the stable per-sector within-IC — the pooled
  overall SN-IC swing is small-group noise): schema-v2 did NOT help on any gate criterion.
  365d Technology within-IC -0.167 -> -0.143 (flat); Consumer Cyclical / Industrials
  unchanged/noise; upside miss rate 0.353 -> 0.375 (worse); winner signed error -0.30 ->
  -0.333 (MORE upside-conservative, worse); CRPS 46.6 -> 49.2 and coverage 0.471 -> 0.438
  (both worse). 180d similar (Tech within-IC 0.429 -> 0.286, worse).
- VERDICT: the gate required within-sector IC up AND upside miss down without CRPS harm — none
  held. The paid schema-v2 lever does NOT pay off. Caveats (small n, one hard year, A1-only,
  raw-center not full-pipeline) mean this is "does not clear the bar to justify a broader
  collect," not a universal disproof — but the direction is consistent single-anchor and
  pooled. **All levers, cheap (A/B/C) and paid (schema-v2), are now exhausted; the A+B champion
  stands as the best model on this panel.**
- Deeper finding: richer authored operating inputs did not make the frontier LLM rank better
  within-sector or price winners higher — the within-sector limitation is the analyst's
  JUDGMENT, not the assumption FORMAT. The path forward is a genuinely different signal or a
  broader universe, not more prompt structure. Ship-dark experimental rows `..._a1_schema2:v1`
  / `..._a2_schema2:v1` left in `forecast_ledger` + `v4_assumption_packets` (tagged, no reader
  queries them).

Edge step-improvement roadmap (2026-07-14) — rigor-preserving, gated:

After A/B (win) + C (falsified) + D (passed) + schema-v2 (paid, failed), the cheap/format levers
are spent. Real gains need a MORE MEASURABLE panel and genuinely NEW information, built on a
rigor spine so we never ship within-noise wins (the schema-v2 trap). Sequenced, each paid phase
gated on a cheaper one proving the ground is solid:

- Rigor spine (all phases): leak-proof PIT; walk-forward + leave-one-anchor-out +
  leave-one-SECTOR-out (falsify, not optimize; never select on the eval fold); significance-gate
  every delta; score the WEAKNESS (within-sector held-out IC), not pooled; forward ledger is the
  only arbiter for public claims.
- **Phase 1 — harden measurement (ZERO-LLM, prerequisite):** baseline battery (factor
  composite: momentum/quality/value/low-vol; consensus-drift naive; sector-neutral null) +
  statistical power (bootstrap CIs, paired Diebold-Mariano for CRPS, sign/rank tests for IC,
  min-detectable-effect at current n). Output: honest "vs factor models" scorecard + required
  sample size. Kill: if a plain factor composite already matches us within-sector, the LLM edge
  re-frames.
- **Phase 2 — widen the evaluation universe (paid, sized by P1):** SOTA panel 30 -> ~100-150
  names across sectors/caps, PIT-gated + leak-audited; re-run A+B falsification at scale. Kill:
  edge evaporates at scale = mega-cap artifact.
- **Phase 3 — information lever (paid, gated on P2):** the ship-dark real-economy-depth program
  (FRED substrate, industry_outlook, value_chain_winners_losers, get_forward_demand) A/B'd vs a
  no-info control. Two hard constraints: must add orthogonal/forward info (verify vs control) AND
  resolve to SINGLE-NAME within-sector positioning. Staged 3a demand/supply -> 3b value-chain
  single-name -> 3c variant-vs-consensus. Gate: within-sector held-out IC up, significance-tested.
- **Phase 4 — economic value (if P3 passes):** sector-neutral long-short on the wide universe,
  risk-adjusted (IR/Sharpe, turnover, drawdown) with a transaction-cost haircut.
- **Phase 5 — forward ledger:** from a cutoff, log live predictions, resolve at 180/365d; the
  arbiter for any external edge claim.

Phase 1 — measurement hardening RESULT (2026-07-14, zero-LLM):

- Built `forecast_significance.py` (bootstrap CIs; paired-diff CI + min-detectable-effect;
  Diebold-Mariano for CRPS; per-anchor IC sign test) + `v4_factor_baseline.py` (PIT 12-1
  momentum, low-vol, composite). Tests green (8). Ran on the 30-name / 4-anchor panel
  (`/tmp/p1_factor.json`, 1000 bootstraps).
- SOBERING, and exactly what P1 was for: on this panel NOTHING within-sector is statistically
  significant. 365d within-sector IC — champion **0.238 [95% CI −0.13, 0.68]**, momentum 0.168,
  Street 0.019; champion-vs-momentum within-sector diff **0.035, p=0.57**. The
  min-detectable-effect at 80% power is **~0.6–1.1** for within-sector IC, while real
  forecasting edges are 0.02–0.05 — i.e. the panel is ~15–30x too small/noisy to measure the
  thing we're trying to improve. low_vol is significantly NEGATIVE within-sector
  (−0.35 [−0.56,−0.03]) in this mega-cap/2022-25 window; momentum ~0.17 (also CI-straddles-zero).
- The ONE significant result: 365d POOLED (cross-sector) IC is positive — champion
  **0.328 [0.06, 0.52]**. So our demonstrable skill is CROSS-sector; within-sector selection is
  aspirational and currently UNMEASURABLE.
- Reconciliation with A/B: those were PAIRED, same-cell overlay gains (low paired variance,
  LOO-stable) — real vs our own prior. This P1 result is about our ABSOLUTE edge vs EXTERNAL
  baselines (momentum/Street), which is NOT yet statistically established. Both can be true.
- Kill-gate reading: AMBER. We do not clearly beat plain 12-1 momentum within-sector (p=0.57),
  but we don't clearly lose either — it's unmeasurable here. The LLM's marginal within-sector
  value over a free factor is unproven; P3's information lever must clear a MODERATE bar to even
  register.
- Implications (update to the roadmap): P2 (widen universe) is now MANDATORY and quantitatively
  justified. MDE ~ 1/sqrt(effective n); widening names 17->~150/anchor AND anchors 4->~8-10 cuts
  MDE ~4-6x to ~0.12-0.17 — enough to detect a MODERATE within-sector edge (>=~0.15), not a tiny
  one. Ambition recalibrated accordingly: target a moderate, measurable within-sector edge, and
  size P2 to make it detectable before spending on P3.

Phase 1.5 — analyst-STRUCTURE review before spending (2026-07-14):

- Reviewed the LLM analyst before funding P2. The isolated-valuation task has three structural
  mismatches to our goal: (1) it prices each name in ISOLATION — within-sector rank is a noisy
  by-product, never the question asked; (2) it is Street-ANCHORED (requires a sell-side target,
  is handed low/mean/high, frames itself as a "Street-aware" experiment) — structural cause of
  consensus-hugging / upside-conservatism; (3) it spends model capacity on heavy valuation
  scaffolding (5yr paths, method weights, SOTP) — where schema-v2 added burden, not signal.
- Restructure built: `v4_comparative_ranking.py` (+ tests) — a COMPARATIVE, PRICE-BLIND task:
  rank a within-sector peer set by forward return, no spot/target/mcap, one call per
  sector-anchor (cheaper than N valuations), output IS the within-sector signal. Scored vs the
  isolated-valuation champion + momentum on the same cells via `forecast_significance`. Dry-run
  stub = zero-cost eyeball; paid path gated on --run-llm --yes. `--show-prompt` renders it.
- The review caught TWO real bugs BEFORE any spend:
  (a) **The SOTA analyst was fed near-empty fundamentals.** `build_pack(blind=True)` returns the
      real content under `evidence` (quality/forensics, growth+margin history, guidance track
      record, consensus dispersion, segments, dated news) — NOT the `financials`/`business_summary`
      keys `_load_pack_summary` extracts. So the isolated champion reasoned from Street targets +
      segment mix + macro briefs + priors, WITHOUT growth history / quality / guidance reliability
      / news — a likely major driver of both the within-sector weakness AND the consensus-anchoring.
      **Fix `_load_pack_summary` to pull `evidence` before any P2 re-collect.**
  (b) The blind `leaked` flag is PRICE/RATING language in news snippets (not time-leakage); scrub
      tainted snippets per-item and keep the peer's clean structured fundamentals rather than
      dropping the whole name. Recovered 5 calls/18 cells -> 20 calls/92 cells across 4 anchors,
      0 drops.
- Cheap structural-validation check READY (awaiting spend go): ~$2.02, 20 sector-anchor A1
  (Opus) calls, 92 ranked cells. Not for significance (P1 says n is too small) — a directional
  go/no-go on whether the comparative/de-anchored structure correlates better with realized
  within-sector order than the isolated valuations did, BEFORE sizing the larger P2 spend.

Phase 1.5 structural check — RAN, LEAK CAUGHT (2026-07-14):

- Fixed `_load_pack_summary` to feed build_pack.evidence, then ran the paid comparative
  price-blind ranking check (~$2.02, 20 A1/Opus sector-anchor calls, 88 cells). It reported an
  apparently huge within-sector IC — 180d 0.563 [0.29,0.72], 365d 0.568 [0.28,0.75] — beating
  momentum with p=0.0 (paired). Too good to be true.
- Adversarial verify (the mandatory step) caught it: build_pack's STRUCTURED evidence is NOT
  point-in-time. `growth_margin_history` / `fundamentals` / `consensus_growth` /
  `guidance_track_record` are byte-identical whether built as-of 2022-01-03 or 2025-01-02 (NVDA
  rev_cagr_5y 0.372 and ebitda_margin_latest 61.7% as-of-2022 are its 2024 levels; a true 2022
  read would show ~37%). Only `snippets` respect as_of. So the ranker was fed FUTURE
  fundamentals — the 0.56 IC is a leakage artifact, DISCARDED. (This is the 0.64->0.28 lesson
  exactly; verify-before-believe did its job before we celebrated or spent on P2.)
- Blast radius: contained. The champion / A-B-C-D overlays / momentum baseline / realized
  outcomes never consumed this evidence (old `_load_pack_summary` was empty; overlays act on
  priced distributions; momentum + realized come from `market_price_daily`). Only this one check
  was contaminated.
- Made safe: both `_load_pack_summary` and `_compact_peer` now feed ONLY the PIT-safe dated
  snippets + static name/sector (leak guard committed `73bc4847`). The structured evidence is
  withheld until it is computed point-in-time.
- NEW BLOCKER (P1.6, prerequisite to a valid comparative test AND to P2): stand up a
  PIT-correct fundamentals source (as-of-anchor growth/margin/quality/guidance from
  `company_facts` period_end/filed dates, or fix build_pack's as_of path), leak-audited by the
  same "does it change with as_of" probe. Without it, the comparative structure can't be fairly
  tested (snippets-only is too thin) and P2 must not collect. Only after P1.6 do we re-run the
  ~$2 comparative check for a VALID read.

Phase 1.6 — leak-free PIT fundamentals (DONE, 2026-07-14):

- `pit_fundamentals.py` computes as-of-anchor growth/margin/quality (revenue growth 1y / CAGR /
  vol, operating & EBITDA margin + margin trend, share-growth/dilution) from `company_facts` via
  the existing PIT `_fact_series` (WHERE filed <= anchor). `leak_audit()` institutionalizes the
  "does it change with as_of?" probe: flags any feature identical across a multi-year anchor gap.
  Tests green (4).
- Verified on prod: NVDA operating margin 27% as-of-2022 vs 37% as-of-2025 (real + moving; NOT
  the leaked build_pack 61%). `pit_clean=True` across 20 symbols / all 7 features (0% identical).
- Coverage audit (staleness, not leak): all 27 held names covered at every anchor, median FY lag
  1.01y (correct PIT — a Dec-FY 10-K files ~Feb), only 2-3 names stale >1.6y (NVDA has a
  company_facts FY gap). Adequate for a valid re-run.
- Wired into BOTH `_compact_peer` (comparative harness) and `_load_pack_summary` (SOTA seat),
  replacing the withheld leaked evidence. This unblocks a VALID comparative re-run AND P2.
- NEXT: re-run the ~$2 comparative check with leak-free PIT fundamentals for a trustworthy read
  on whether the comparative/de-anchored STRUCTURE actually lifts within-sector selection (the
  earlier 0.56 was the leak). Then, only on a real signal, size + run P2.

Phase 1.5 valid re-run + Phase 1.7 anonymized discriminator — DECISIVE (2026-07-14):

- Valid leak-free comparative re-run (PIT fundamentals, ~$2): within-sector IC held at 0.49
  (180d) / 0.498 (365d), still beat momentum (p=0.006). Did NOT collapse — but 0.49 is still
  implausibly high (real ICs 0.03-0.10), so a second confound was suspected: LLM training-data
  MEMORIZATION of these famous mega-caps' 2022-2025 outcomes (PIT context can't remove
  weight-baked knowledge; cutoff-matched models needed per the north-star note).
- P1.7 anonymized discriminator (added anonymize + include_news modes; two matched arms, same
  PIT fundamentals, toggling only identity; ~$3.7 A1/Opus):
  - named fund-only: 365d within-sector IC **0.532 [0.26,0.70]**, beats momentum p=0.002.
  - ANONYMIZED (generic labels, no name/ticker/period/news): 365d within-sector IC
    **-0.003 [-0.28,0.27]**, does NOT beat momentum (p=0.52).
  - Gap ~0.53 = pure identity effect; the matched named-NO-NEWS control rules out news.
- VERDICT: the comparative "edge" is **entirely training-data memorization**. With identity
  stripped, the frontier model has **ZERO within-sector fundamental skill** on this universe —
  it recalls that NVDA beat INTC, it does not reason it from the fundamentals we so carefully
  de-leaked. The comparative-structure "win" was an illusion.
- BIG methodological consequence: **LLM-analyst backtests on well-known names at pre-cutoff
  anchors are structurally confounded by memorization.** This retro-explains the SOTA champion's
  within-sector signal too (it saw real tickers). P2 (widen the famous-name universe) does NOT
  fix this — bigger set of memorizable names is still memorized. The ONLY valid measures of LLM
  within-sector skill are: (a) a FORWARD LEDGER on post-cutoff anchors resolved live, (b)
  cutoff-matched vintage models, or (c) a universe of genuinely obscure names. The mechanical
  factor baselines (momentum ~0.17) are the only NON-memorized within-sector signal we actually
  have today.
- Roadmap update: SUSPEND P2 (universe widen won't fix memorization). Re-prioritize toward the
  forward ledger (was P5) as the sole trustworthy LLM validation, and lean on quant-factor
  signals (non-memorized) for any near-term within-sector claim. All harness/leak-audit/
  significance infra built this session (`forecast_significance`, `pit_fundamentals.leak_audit`,
  anonymized discriminator) carries forward as the rigor spine.

Phase 1.8 — cutoff-matched validation CONFIRMS memorization (2026-07-15):

- Availability check first: ALL cutoff-matched proprietary models for our anchors are already
  RETIRED — Claude 3/3.5/3.7 return 404, OpenAI was quota-dead (now topped up). No OSS inference
  key set. The "vanishing resource" risk is real: providers have deleted the exact models a
  legacy backtest would need. Open-source (frozen weights) is the durable path for future work.
- Ran the NAMED, full-context comparative ranking with **GPT-4o (cutoff Oct 2023)** — outcome-
  blind for both the 2024-01-02 and 2025-01-02 anchors, single fixed model (no capability
  confound across anchors), via the (now-credited) OpenAI seat. `--model` override added.
- RESULT: GPT-4o within-sector IC **0.001 [-0.32,0.34]** (180d) / **-0.002 [-0.36,0.38]** (365d)
  — ZERO, WITH full company identity + industry/value-chain context available. Momentum on the
  same 2-anchor subset scored 0.37-0.39 (the mechanical factor BEATS the cutoff-matched LLM).
- TRIANGULATION: two independent methods now agree the edge is memorization —
  (a) anonymized Opus (hide identity, keep the outcome-knowing model) → IC 0.00;
  (b) cutoff-matched GPT-4o (keep identity+value-chain, use an outcome-blind model) → IC 0.00.
  Different failure modes, same answer. The Opus-named 0.49-0.53 was entirely recall of
  2024-2025 outcomes.
- Value-chain caveat resolved: even WITH full named context (which enables value-chain/
  competitive reasoning), the cutoff-matched model has NO within-sector skill. So the
  information lever as "give the LLM context and ask it to rank" does not work at gpt-4o
  capability — it needs STRUCTURED/QUANTIFIED forward signals, or the target (1yr within-sector
  return from PIT fundamentals) is near-unpredictable at this capability tier.
- Honest scope limit: this tests gpt-4o-class capability (the strongest OUTCOME-BLIND model we
  can get for 2024/25). Whether FRONTIER-class (Opus-4.8) reasoning has genuine within-sector
  skill is UNTESTABLE by backtest — no frontier model has a pre-2024 cutoff — so only a FORWARD
  LEDGER (frontier model on post-2026 unknowns) can answer it.
- Net for the roadmap: (1) the LLM-analyst within-sector "edge" is confirmed unreal (memorization);
  (2) the only honest within-sector signal today is the mechanical FACTOR (momentum); (3) test
  frontier genuine skill ONLY via the forward ledger; (4) any information-lever bet must be
  structured/quantified, not "context to an LLM." All rigor infra (significance, leak-audit,
  anonymizer, cutoff-matched seat) carries forward.

Phase 1.8b — DIRECT cutoff-matched validation of the SOTA CHAMPION pipeline (2026-07-15):

- Prior P1.8 ran the new comparative harness with GPT-4o. This runs the ACTUAL SOTA
  isolated-valuation champion pipeline (`v4_sota_analyst_packets`, the a1 the whole A/B/C/D
  work was built on) with A1/A2=GPT-4o (Oct 2023 cutoff, outcome-blind), variant-tag
  gpt4o_cutoff, at 2024+2025 anchors (88 rows/26 syms), then compared within-sector IC to the
  memorized (Opus) a1:v1 on the same cells via v4_sota_schema_pilot_compare.
- RESULT (the direct validation of the actual prior results): within-sector IC collapses
  180d 0.252 -> 0.079, 365d 0.168 -> 0.008; pooled 365d 0.141 -> -0.119; CRPS 38.7 -> 44.2.
  The SOTA champion's within-sector (and even cross-sector) signal was MEMORIZATION.
- Triangulated across THREE independent tests, all ~0 genuine within-sector skill: anonymized
  Opus (comparative) 0.00; cutoff-matched GPT-4o (comparative) 0.00; cutoff-matched GPT-4o (the
  real champion pipeline) 0.008@365d. Caveat: GPT-4o < Opus capability contributes to the drop,
  but the anonymized-Opus test isolates memorization with NO capability confound, so robust.
- Ship-dark experimental `..._a1_gpt4o_cutoff:v1` rows left tagged in prod (no reader queries).

Phase 1.8c — FULL original scorecard re-run with GPT-4o on post-cutoff anchors (2026-07-15):

- Ran the ORIGINAL 4-bucket leaderboard (CRPS/abs-p50/coverage/pooled-IC/SN-IC/L-S) on the
  GPT-4o cutoff-matched champion (a1_gpt4o_cutoff) vs the memorized Opus champion, calibrated V4,
  momentum, and Street — at the ONLY GPT-4o-memorization-free anchors, 2024-01-02 + 2025-01-02.
- EVERY bucket collapses when memorization is removed (365d, Opus->GPT-4o): CRPS 38.7->44.2,
  abs-p50 21.2->23.0, coverage 0.62->0.23, pooled IC 0.141->-0.119, SN-IC 0.168->0.008, L/S
  0.117->-0.132. 180d same story. So the entire original result set was memorization-inflated
  across ALL four buckets, not just within-sector rank.
- The memorization-free LLM champion is WORSE than a free momentum factor on ranking (momentum
  SN-IC 0.14-0.23, pooled 0.31-0.47 vs GPT-4o 0.01-0.08 / -0.12-0.05) and worse than calibrated
  V4 on essentially everything. The only signals that survive memorization removal are MECHANICAL:
  momentum + calibrated V4 (deterministic rank-tilt).
- Caveats: GPT-4o < Opus capability (the coverage 0.16-0.23 collapse is partly a calibration/
  capability effect), small n (2 anchors); but anonymized-Opus (0.00, no capability confound)
  already isolated memorization. Ship-dark `..._gpt4o_cutoff:v1` rows left tagged in prod.

**Success is not "we beat Rentec."** It is: at 180–365d, better-calibrated and less-biased than the
individual-analyst panel and the consensus baseline, ACROSS A CYCLE — first proven on the
walk-forward backtest (development), then on the forward ledger (public claim). A real, defensible,
sellable edge, and a fight we can win.

CORRECTION (2026-07-15): calibrated V4 is NOT a clean memorization-free baseline. Per
v4_packet_generator.py it is built from Street spread + the ANALYST-POD PROXY (proxy_scalar /
seat_output_json = an LLM analyst-seat 'notch' signal) + rank tilt. The pod seats were run with
current (memorizing) models at the historical anchors, so calibrated V4's rank tilt is
memorization-inflated. Therefore, in the P1.8c scorecard the ONLY genuinely memorization-free,
non-LLM signal is MOMENTUM (pure price factor). GPT-4o (memorization-free) loses to calibrated V4
for two reasons, neither being real forecasting superiority: (1) calibrated V4's LLM pod tilt is
memorized; (2) GPT-4o is weaker + poorly calibrated (coverage collapse). Supersedes the earlier
'momentum + calibrated V4 survive as honest signals' — only momentum is clean.

Cutoff-matched research infra READY (2026-07-15, commit `7e4c4a92`): built the memorization-free
research matrix substrate. (1) `pit_fundamentals.pit_context()` = anchor/horizon-agnostic eval
context (spot + realized_<h>d + sector from market_price_daily + company_profiles) with an
unresolved-horizon guard — replaces the SOTA-panel-only xe_iter_context so ANY anchor + 90/180/270/365d
work. (2) `v4_comparative_ranking` gained: OpenRouter provider path (OpenAI-compatible, key from
OPENROUTER_API_KEY set by USER as a Fly secret — I don't handle it), `_infer_provider` (vendor/model
-> openrouter), pit_context wiring, OPTIONAL champion comparison (only where SOTA rows exist),
horizon-generic prompt+stub, research-grid default anchors 2024-07..2026-04 + horizons 90/180/270/365,
--symbols. Data coverage verified: prices thru 2026-07-07, all 30 sectors, sell-side thru Apr 2026,
recent anchors 90d-resolved. Stub-validated end-to-end (90d 78 cells, 180d 52).
RESEARCH LADDER (cutoff-matched model per anchor, all memorization-free; run vs momentum baseline,
significance-gated; a design that beats momentum on cutoff-matched cells graduates to the forward
ledger with a frontier model — older-model-works => frontier-works per benchmarks):
  2024-07 -> o3/GPT-4.1 (Jun'24) or Llama-3.1-405B (Dec'23) | max 365d
  2025-01 -> Grok-4 (Nov'24)/DeepSeek-R1 (Jul'24) | max 365d
  2025-07 -> Claude-4 (Mar'25)/Gemini-2.5 (Jan'25) | max 365d
  2025-10 -> GPT-5.2/Claude-4.6 (Aug'25) | max 270d
  2026-01 -> GPT-5.5/Grok-4.3 (Dec'25) | max 180d
  2026-04 -> Opus-4.8 (Jan'26) THE FRONTIER, memorization-free | max 90d
Multi-horizon (90d+) per user: don't restrict to 365d; short horizons on recent anchors unlock
near-frontier/frontier models memorization-free NOW (a retrospective forward ledger).
NEXT: user sets OPENROUTER_API_KEY Fly secret, then run the design across the matrix.

Universe expansion + real-economy architecture design (2026-07-15): `research_config.py` = frozen
178-name PIT-covered universe (~6x SOTA-30, 11 sectors) + quarterly anchors 2024-01..2026-04 (power
upgrade, per-sector n ~2-3 -> ~10-16). Design doc `docs/forecasting/real-economy-architecture.md`:
5-layer multi-signal forecaster built on SIGNAL INDEPENDENCE (prior architectures all recombine one
memorized LLM-over-fundamentals signal). L1 independent PIT signal substrate -> L2 deterministic base
(the baseline) -> L3 LLM analyst pod (bounded tilt on L2, deterministic tools, cutoff-matched) -> L4
calibration -> L5 ablation eval (each layer must beat the one below memorization-free). Build seq:
L1+L2 zero-LLM vs momentum FIRST, then add Demand analyst + ablate, then more analysts. Reuses
pit_fundamentals/pit_context/real-economy-depth/LA-tools/A-B-overlays/forecast_significance.

L1+L2 deterministic quant floor — FIRST INSTITUTIONAL SCORECARD (2026-07-15, commit `5a8a00f5`, via
background build session). Built quant_signals.py (L1 PIT signal substrate: 12-1 momentum, 3/6m trend,
low-vol, PIT growth/quality/value) + quant_base.py (L2 fixed-weight composite, un-fitted = no Goodhart)
+ quant_base_scorecard.py, on the 178-name x 10 quarterly-anchor grid, PIT + leak-audited (pit_clean=True).
24 tests pass. RESULT — the FIRST defensible POSITIVE + a kill:
- **Momentum ALONE is the real floor:** dollar- & sector-neutral momentum LONG-SHORT book -> net-of-cost
  (10bps) Sharpe ~+1.1 at the 90d quarterly horizon (n=10 non-overlapping rebalances), memorization-free
  (mechanical/PIT). 90d sn-IC ~+0.07 CI [0.019,0.128] (excludes 0).
- **The fundamental composite (L2) FAILS the kill-gate: it does NOT beat momentum — it significantly
  DEGRADES it** (composite IC ~0 vs momentum ~+0.07; composite-minus-momentum diff negative & p<0.05 on
  pooled-IC/sn-IC/spread/magnitude-corr at all horizons). Adding PIT quality/growth/value to momentum
  washes out the signal. => Fundamentals are NOT additive at defensible weights (a falsification, not a
  tuned claim).
- Momentum's long-only index-beating (annRet +34% vs mkt +18%) is LEVERED BETA (beta~2.2), market-model
  alpha NEGATIVE at 90d, +0.07 only at 365d -> the genuine ALPHA lives in the beta-stripped L/S book.
DESIGN CONSEQUENCE: ship MOMENTUM as the deterministic floor (L2 != fundamental composite). The bar the
LLM layer (L3) must clear is momentum's ~+1.1 net L/S Sharpe; any fundamental / real-economy signal must
be shown to ADD to momentum, not dilute it. Caveats: small n (10), bull-market 2024-26 sample (market
Sharpe regime-inflated; the market-neutral L/S numbers are the robust ones), 180/365d portfolio series
OVERLAP (read as ranking context, not clean track records), earnings-yield feature noisy (XBRL unit drift).


DEMAND-SURPRISE ablation — does a PIT real-economy/demand signal ADD to momentum? (2026-07-15,
commit 3be7cd5f, zero-LLM, 178x quarterly grid, leak_audit pit_clean=True). Data reality first:
consensus_estimates is NOT vintaged (all fetched_at >= 2026-03) so estimate-REVISION momentum
(the ideal forward-demand-expectations signal) is look-ahead for 2024/25 anchors -> only
forward-ledgerable, EXCLUDED. earnings_actuals IS genuinely PIT (reported_at) -> built the honest
demand-surprise signal (eps_surprise + revenue-surprise[actual vs Street rev est] + 4q surprise-trend,
strictly reported_at<anchor). RESULT = ANOTHER KILL (same shape as the fundamental composite):
- **Demand does NOT add to momentum; at longer horizons it HURTS.**
- 90d (primary, non-overlapping): MOM L/S net Sharpe 1.07 / sn-IC 0.069; MOM+DEM Sharpe 1.073 (identical,
  +0.005 = noise) but sn-IC 0.059 (LOWER); all 4 keeper metrics' add-diffs non-significant (p 0.61-0.92)
  AND IC diffs slightly NEGATIVE. Demand ALONE weak: sn-IC 0.010.
- 180d: MOM+DEM Sharpe 0.44 vs MOM 0.77; sn-IC add-diff significantly NEGATIVE (p=0.028). 365d: MOM+DEM
  0.20 vs 0.34; pooled+sn IC add-diffs significantly NEGATIVE (p=0.014/0.016). Demand alone sn-IC decays
  to -0.086. (NB: the runner's auto _verdict said "WEAK" because it only checks 90d Sharpe > mom; the
  honest read across horizons is DOES-NOT-ADD/HURTS.)
IMPLICATION: two of the three buildable deterministic 'independent' signals (fundamentals, demand-surprise)
FAIL to add to momentum. Momentum stays the robust memorization-free floor. The cheap PIT-backtestable
levers are now EXHAUSTED. The only untested orthogonal real-economy levers are (a) macro/sector/value-chain
demand -- NOT deployed to prod (no FRED substrate on Fly), not easily PIT-backtestable; (b) forward
estimate-revision momentum -- forward-ledger ONLY (not vintaged). So the next honest fork is: ship momentum
as the product floor, OR stand up a forward ledger (memorization-free by construction) to test revision-
momentum + an LLM demand-integration layer going forward. No more cheap backtest wins to be had.


P1 RESULT — regime/macro-factor tilt ADDS to momentum (2026-07-15, commits 933d3e29+bd53b073,
deterministic/PIT/WALK-FORWARD, zero LLM, 178 universe × 46 quarterly anchors 2015-2026, ~163 names/anchor,
7 deep FRED factors [rate10y/curve/credit(BAA10Y)/USD/growth(INDPRO)/breakeven/VIX], betas recomputed PIT,
ridge premia fit ONLY on anchors whose label resolved before the prediction date [overlap-leak fixed]).
THE FIRST STRUCTURAL BEAT of momentum from hard economic data:
- **90d (clean, NON-overlapping):** momentum L/S net Sharpe 0.72; **macro-ALONE 0.81 (beats momentum)**;
  mom+macro (equal-wt) **0.89 (+23% vs mom)**. ADD-over-momentum significant on 3/4 metrics
  (pooled_ic +0.034 p≈0, top_bottom_spread +0.025 p≈0, magnitude_corr +0.038 p≈0; sn_ic +0.017 p=0.12 NS).
  macro pooled_ic 0.055 ≈ 2.8× momentum's 0.019. macro L/S alpha +0.041 (beta-stripped → genuine, not beta).
- **180d (overlap):** macro-alone 0.69 beats mom 0.64; both 0.72; ADD 3/4 sig (sn_ic p=0.096 NS).
- **365d (overlap):** macro-alone Sharpe 0.44 < mom 0.50 (worse standalone timing) BUT adds significant IC on
  4/4 (pooled +0.052, sn_ic +0.031, spread +0.165, magnitude +0.039); both 0.52. Macro is a strong long-horizon
  RANKER whose L/S vol/timing degrades — ranking info ≠ portfolio Sharpe.
NET: macro adds to momentum at every horizon; combining lifts net L/S Sharpe everywhere. Softest spot =
within-sector IC at short horizons (macro's edge is partly cross-sector/factor bets → sn_ic adds less; fine,
portfolio layer is sector-neutral and pooled/spread/magnitude drive the Sharpe gain). Betas economically
coherent (banks +rate, all -VIX). CAVEATS: 180/365d EVAL windows still overlap (train leak fixed, but the L/S
series aren't independent → read 90d as cleanest); factor set (7) not tuned on eval (not Goodhart) but LOSO-
factor/sub-period/ridge-alpha robustness is the next check; equal-wt blend is naive (macro likely deserves
horizon-dependent weight). Runtime: bootstrap dominates (n_boot=500 → ~30min; betas only 41s). VERDICT: P1
SUCCEEDS — the structured real-economy thesis is validated at layer A. Modules: factor_panel/macro_betas/
macro_factor_backtest + test_macro_factor_p1 (7 tests). Deep FRED factor panel backfilled to prod
macro_fred_series (additive). NEXT: robustness pass on A, then P2 (demand-supply cycle) — or tune the blend.
