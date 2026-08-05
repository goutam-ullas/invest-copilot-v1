# Result — country_cycle:v1 (cycle-conditioned country rotation): REJECT

**Run 2026-08-05** under `prereg-country-cycle-pod-v1.md` (single declared spec,
no grid). Eval: `app/evals/country_cycle_pod.py`. Universe: 22 country ETFs ↔
23 BIS economies; signals from `macro_country_series` with published_at ≤ anchor.
Sample: 1996-05 → 2026-08, **364 monthly anchors** (the full declared window).

## The declared read

| Metric | Value | Declared rule |
|---|---|---|
| Net annual return | **−1.5%** | REJECT if ≤ 0 → **trips** |
| Net Sharpe (descriptive) | −0.10 | no bar (MDE 0.52, declared) |
| Halves (ann. mean) | H1 +2.4% / H2 **−5.4%** | REJECT if sign flip → **trips** |
| Corr to SPY | −0.25 | (decorrelated — moot) |
| Crisis windows | GFC −3.6%, COVID −9.7%, 2022 −15.1% | loses in ALL three — not a hedge, not a diversifier that shows up when needed |
| R1 placebo (extra 6m lag) | −0.5%/yr | nothing to decay — both ≈ 0 |
| Max drawdown | −87% (29y of negative drift compounding) | — |

**Verdict: REJECT** (two independent trips of the declared rules). Not wired,
not sealed, no post-hoc rescue attempted. Joins the documented-negative shelf
(value_gtaa, credit-v1-as-HYG, FTD, curvature, …).

## Why this is informative, not just dead

The book expressed the validated template LITERALLY: long the countries whose
PUBLISHED cycle state looks early-cycle (easing, cool credit, cool inflation),
short the late-cycle ones. It fails net-of-costs over 29 years while the same
inputs carry real crisis information (Phase 2: EWI AUC 0.62). The coherent
reading is the one Bridgewater itself states as first principles: **returns
price the SURPRISE relative to what is discounted, not the visible state** —
published policy rates, credit ratios, and CPI are exactly the information
asset prices already carry. A state that predicts the ECONOMY (weakly, slowly)
does not thereby predict RELATIVE asset returns.

Consistent with the house's repeated wall: slow public-macro LEVEL/state
signals keep failing as books (credit-level timing, breakeven momentum,
curvature, macro Layer-A-as-seat) even when the underlying axis is real.

## What survives this reject

1. **The state engine's classification is unchanged and vindicated** — states
   are covariates/risk-states; this run is the direct demonstration that the
   tradable-signal reading fails even cross-sectionally.
2. **The EWI hedge-sizing route (Phase 3 book #3) is untouched** — it consumes
   the SAME information in the hedge role (sizing protection when crisis odds
   are elevated), where the AUC-0.62 slow signal is fit for purpose and no
   Sharpe bar applies.
3. A **surprise-formulation v2** (cycle-state REVISIONS vs consensus/discounted
   paths, not levels) is a genuinely different hypothesis and would need its
   own prereg. NOT run here; the level formulation cannot be rescued into it.

## Post-hoc observations (NOT pre-registered, cannot alter the verdict)

- H1 (+2.4%, 1996-2011) vs H2 (−5.4%, 2011-2026) mirrors the post-2010
  crowding/decay pattern seen in other public-macro signals.
- The persistent SHORT of hot-inflation EM (Brazil/Mexico high-target names)
  frequently shorted high-carry recoveries — the inflation_coolness component
  likely fights the FX-carry premium embedded in EM equity total returns.
