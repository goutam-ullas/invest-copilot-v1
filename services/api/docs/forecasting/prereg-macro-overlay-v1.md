# Pre-registration — multistrat_mvf_mo (macro-aware allocator track), v1

**Declared 2026-08-06, BEFORE the track's first seal and BEFORE the paired
backtest was run.** Registration constants: `book_registry.MO_PRE_REGISTRATION`
(`book:v1-mo`). Companion result doc: `result-macro-overlay-v1.md`.

## Why this exists (Phase 6-A of the Dalio-engine program)

The consumption research (2026-08-06 workflow) found the fund book almost
entirely macro-blind: the cycle-state engine feeds nothing in the book stack;
the allocators are state-blind except one credit-crisis scalar on
`multistrat_rp`; `persist_multistrat_mvf_vt` computes the drawdown state and
discards it; and the three books that measurably delegate crisis containment
to the allocator carry the record's largest crisis losses (merger_arb GFC
−43.2% / COVID −22.4%; credit_carry GFC −18.1%; fx_carry GFC −17.1%).
External evidence validates exactly one consumption style: **macro state as a
RISK-MODEL and SIZING input in a separately-attributed track** (stock-bond
correlation literature; Man AHL's de-gearing overlays; the in-house survivals:
credit-crisis guard, ewi hedge-sizing) — and refutes state-gated entries/exits.

## Supersession note (explicit, as required)

`prereg-cycle-state-covariates-v1.md` declared the cycle states MAY NOT size
positions and anticipated that "any sizing use needs a NEW prereg declaration."
This is that declaration, scoped ONLY to the `multistrat_mvf_mo` track below.
The covariates declaration remains in force for everything else.

## The track (ONE new parallel label; zero mutation of sealed tracks)

`combined_book.persist_multistrat_mvf_mo` mirrors `persist_multistrat_mvf_vt`
(floored-MV weights + vol-target leverage) and adds THREE mechanisms — all
sizing, all always-on and monotone, none directional:

- **M1 — drawdown/crisis de-risk (the discarded-state fix):** apply the
  existing `_derisk_factor(crisis, dd)` (0.6× on crisis; linear to 0.5× floor
  at −10% trailing DD) in the leverage path. `crisis` := latest US
  `macro_cycle_state.stdc_phase ∈ {recession_tight, recession_easing}`
  (staleness bound 45 days; missing state → no de-risk).
- **M2 — fragile-trio scalar:** per-spec weight multiplier on
  {fx_carry, merger_arb, credit_carry}: 1.0 at LTDC pressure ≤ 0, linear to
  **0.6× at pressure ≥ +1.5** (pressure = the `ewi_hedge_pressure_monitor`
  construction — mean of one-sided credit-gap z and DSR z). Missing → 1.0.
- **M3 — inflation-state covariance uplift:** if the trailing 12 published US
  CPI-yoy readings are ALL > 3.0% (sustained inflation, the correlation-regime
  threshold from the literature), measured trailing book vol is multiplied by
  **1.2** before the vol-target division (treating stock-bond correlation as
  positive-regime risk the trailing window may not yet carry) → lower leverage.

Declared constants: fragile floor 0.6, pressure ramp [0, +1.5], CPI threshold
3.0% × 12 months, vol uplift 1.2, state staleness ≤ 45 days. No other
mechanism, band, or constant may be added or tuned after this declaration.

## Multiplicity (the family extension, per the registry's own rule)

Adding an allocator requires a new registration id: `book:v1-mo` extends the
secondary family to {mv, mvf, mvf_vt, **mvf_mo**} → family_size 4, Bonferroni
adjusted alpha **0.0125**, primary allocator unchanged (`multistrat_rp`).
The F7 multi-track max-statistic caveat applies and is restated here: six
parallel sealed tracks constitute a selection surface; any future "mvf_mo wins"
claim must clear the corrected alpha against the control, never a naive read.

## Validation protocol (declared)

1. **Paired historical comparison** (risk metrics only — Sharpe descriptive):
   base (mvf_vt replica) vs overlay book on identical months, mechanisms
   reconstructed from RAW archival series with published_at lags (pressure and
   CPI persistence exactly as in the live rules; crisis via the STDC
   contracting conditions on archival unemployment/GDP — **current-vintage
   diagnostic caveat declared**, same status as the ewi_hedge backtest).
   Declared reads: Δ ann vol, Δ maxDD, Δ crisis-window returns (GFC-if-covered,
   COVID, 2022), calm-period drag. EXPECTATION declared: modest risk reduction,
   small drag; there is NO Sharpe bar and no admission claim from this backtest.
2. **Forward arbitration:** the sealed track accrues beside the other five;
   any adoption/kill decision at ≥24 matured monthly anchors, against the
   control at the corrected alpha.
3. **Kill criteria:** forward maxDD or vol WORSE than `multistrat_mvf_vt` over
   the first 24 matured anchors with no offsetting crisis-window protection →
   retire the label (write-once record stands).

## Seal hygiene

The label registers in `SEAL_SLEEVE_AUDIT` at each seal (empirical
classification, fail-closed) and first seals only at the next monthly cadence
run — strictly AFTER this declaration and its registry constants are committed.
