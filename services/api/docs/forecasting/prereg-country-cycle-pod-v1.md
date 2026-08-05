# Pre-registration — country_cycle:v1 (cycle-conditioned country rotation)

**Declared 2026-08-05, BEFORE the backtest was run.** Companion result doc:
`result-country-cycle-pod-v1.md`. Eval: `app/evals/country_cycle_pod.py`.

## Thesis (from the validated template calibration)

Dalio-engine Phase 3, book #1. Phase 2 validated the cross-country debt-cycle
template DIRECTIONALLY (credit run-up into stress p≈0; equity underperformance
through late-cycle/crisis states p≈0; EWI AUC 0.62 — information exists but is
weak/slow). The power-feasible expression is CROSS-SECTIONAL: rank countries by
relative cycle position monthly and trade the spread — early-cycle-like
countries (easing policy, cool credit, cool inflation) over late-cycle-like
ones (tightening, hot credit expansion, hot inflation).

## Power arithmetic (computed FIRST, per house doctrine)

~29 years × 12 = ~350 monthly anchors. Annualized-Sharpe SE ≈ 1/√29 ≈ 0.19 →
**MDE(80% power, 5% two-sided) ≈ 0.52** — a realistic 0.2–0.4 Sharpe CANNOT be
established as significant in-sample. Therefore: **no alpha claim is sought.**
Sharpe is reported descriptively; admission is sought in the **DIVERSIFIER
role** (`pod_admission_routed` v2): corr-to-COMBINED-book ≤ 0.30 (corr SE ≈
1/√350 ≈ 0.053 — measurable), LOO risk-reduction ≥ 5%, tail-corr delta ≤ 0.20,
net-of-cost positive point estimate, both-halves same-sign (directional
consistency, not significance). Forward ledger arbitrates thereafter.

## Declared spec (ONE spec; no grid, no variants beyond the robustness below)

- **Universe**: iShares single-country ETFs with BIS coverage + SPY/FXI/INDA:
  SPY(us) EWJ(jp) EWG(de) EWU(gb) EWC(ca) EWA(au) EWL(ch) EWQ(fr) EWP(es)
  EWI(it) EWD(se) EWH(hk) EWS(sg) EWN(nl) EWW(mx) EWZ(br) EWY(kr) EZA(za)
  EWM(my) EWK(be) FXI(cn) INDA(in). ETFs enter when priced; countries need ≥2
  of the 3 signal components that month, else excluded.
- **Signal at month-end t** (all inputs from `macro_country_series` with
  `published_at ≤ t` — the documented-lag PIT discipline; BIS series are
  archival actuals with moderate revision risk, declared as the standard
  fund-side approximation):
  1. `easing_impulse` = −Δ6m policy_rate (BIS CBPOL)
  2. `credit_coolness` = −Δ3y credit/GDP (BIS WS_TC private; the T2-validated
     EWI, inverted — cool credit = early-cycle room)
  3. `inflation_coolness` = −(cpi_yoy − target); target 2.0, except 3.0 for
     EM {cn, in, br, mx, za, my}
  Composite = mean of the cross-sectional z-scores of available components.
- **Book**: long top-3 / short bottom-3 equal-weight, dollar-neutral (the
  country-rotation lesson: demean strips global beta, keeps relative rotation),
  hold 1 month, monthly rebalance.
- **Returns**: `close_tr` (total return — the dividend-blind trap is known).
  **Costs**: 15 bps × turnover.
- **Sample**: earliest month with ≥8 eligible countries, through 2026-06.

## Declared robustness checks (the only additional runs)

- R1 *Staleness placebo*: signal lagged an extra 6 months → the spread should
  decay toward 0 (verifies the result isn't a slow artifact that any stale
  ranking captures).
- R2 *Split halves*: net mean return same sign in both halves.
- R3 *Crisis windows*: net return through 2008-09/2020-03/2022 reported
  (diversifier behavior, no bar).

## Verdict rules (declared)

- **CANDIDATE-ADMIT (diversifier)** if: corr-to-combined-book ≤ 0.30 AND
  net-of-cost mean > 0 AND both halves same-sign AND R1 decays.
  (LOO risk-reduction is measured at wiring time on the prod book — recorded
  as a wiring precondition, not skipped.)
- **REJECT** if corr > 0.30 or net ≤ 0 or halves flip or R1 does not decay.
- Anything else → INCONCLUSIVE, forward-track only.
No parameter changes after this declaration; exploratory findings go to a
post-hoc section, clearly labeled, and cannot rescue a REJECT.
