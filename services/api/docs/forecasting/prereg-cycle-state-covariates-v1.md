# Pre-registration — cycle-state covariates on the forward record (v1)

**Declared 2026-08-05.** Dalio-engine Phase 3, item 4 (the arms:v2
bar-quality-stratification precedent, extended to the macro cycle states).

## What is declared

From the first prod run of `job_macro_country_cycle_state` onward, each monthly
`macro_cycle_state` row (content-addressed, write-once, governance-labeled)
constitutes the **covariate record** for its calendar month. The following
fields are declared as **stratification covariates** for FUTURE readouts of
already-sealed books and arms:

1. `stdc_phase` (us) — six-phase short-term cycle label
2. `mp_regime` (us) — mp1 / mp2 / mp3
3. `ltdc_json.ltdc_composite_0_100` (us) — banded LOW (<40) / MID (40-60) / HIGH (>60)
4. `ltdc_json.ewi_hedge_multiplier_monitor` (us) — 0.5 / 1.0 / 1.5
   (already its own forward monitor per `result-ewi-hedge-sizing-v1.md`)

**Join rule (declared):** a ledger anchor in calendar month M joins the
`macro_cycle_state` row for region 'us' with the latest `asof_date` in M
(`governance_status` may be `research_candidate_unaccepted` — the covariate
use does not require product acceptance, only the sealed write-once record).

## What these covariates may and may not do

- **MAY**: stratify SECONDARY analyses of matured outcomes ("did the
  neutral_ls edge differ across stdc_phase?"), with multiplicity control in
  the style of arms:v2 (Bonferroni across declared strata families). They are
  DESCRIPTIVE conditioning variables for understanding, not gates.
- **MAY NOT**: gate accrual, size positions, alter seals or weights, or be
  cited as validated signals. Cycle-timing is structurally unvalidatable as
  alpha under the house gates (power audit; ~11 independent cycles since 1950)
  — a stratified readout at monthly anchor counts can at best characterize
  regime-dependence of ALREADY-validated books, never establish new edge.

## Power honesty (declared)

Phase-conditional strata accrue at the pace of phases, not months: within any
3-year forward window, expect 2-4 distinct stdc_phase values and 1-2 mp_regime
values with wildly unbalanced n. Declared consequence: stratified readouts
report per-stratum n and refuse interpretation below **12 matured monthly
anchors per stratum**; strata below that floor are reported as
"insufficient-n" — never pooled into a favorable-looking remainder.

## Retroactivity (declared exclusion)

NO retroactive covariates. `macro_cycle_state` rejects historical anchors by
design (current-vintage ≠ PIT); the covariate record begins when the prod
monthly job first runs. Backfilling states for past ledger anchors from
current-vintage data is prohibited and would void this declaration.
