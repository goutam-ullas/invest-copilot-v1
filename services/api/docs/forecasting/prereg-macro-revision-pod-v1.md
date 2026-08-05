# Pre-registration — macro_revision:v1 (revision-reactive cross-asset sleeve)

**Declared 2026-08-06, BEFORE the backtest was run.** Companion result doc:
`result-macro-revision-pod-v1.md`. Eval: `app/evals/macro_revision_pod.py`.

## Thesis (the declared successor to the country_cycle:v1 reject)

country_cycle:v1 established that published macro LEVELS are discounted. The
macro-momentum literature (AQR economic trend; surprise-momentum studies)
supports the different claim that markets underreact to CHANGES in the
fundamental outlook — with the vendor backtest Sharpes treated as marketing
and only the sign treated as real. Our vintage-PIT WEO panel makes the
revision objects honestly backtestable: each edition is a dated document, so
"the consensus path just moved" is an observable event with no lookahead.
This sleeve reacts to those events across ASSET CLASSES (not countries):
growth revised up → pro-growth assets; inflation revised up → inflation
assets. Timing-free by construction: react-and-hold, never anticipate.

## Power (computed FIRST)

2008-11 → 2026-07 ≈ 213 monthly observations ≈ 17.8y → annualized-Sharpe SE ≈
0.24 → **MDE(80%) ≈ 0.66**. A plausible 0.2-0.4 Sharpe is NOT establishable →
**no alpha claim**; DIVERSIFIER-role bars only (corr-to-combined-book ≤ 0.30,
net-of-cost positive point, both halves same-sign, crisis-window behavior
reported). Additional honesty: WEO revisions arrive 2×/yr → only ~36
independent signal events; the monthly grid inflates apparent n (declared;
event count reported alongside).

## Declared spec (ONE spec; no grid)

- **Signal at month-end t** (region `us`; from `macro_expectations`,
  vintages ≤ t): the latest vintage's revision vs the prior vintage, per
  subject k ∈ {gdp_growth, cpi_inflation}: rev_k = mean of the current-year
  and next-year target revisions (shared targets across adjacent editions).
  Standardize: z_k = rev_k / σ_k, σ_k = std of ALL PRIOR vintages' revisions
  (expanding, minimum 6 prior; fewer → that axis contributes 0). Clamp z_k to
  [−2, +2].
- **Asset bias map** (integer, literature-derived, no fractional tuning):
  SPY {growth +1, inflation −1} · TLT {growth −1, inflation −1} ·
  GLD {inflation +1} · DBC {growth +1, inflation +1}.
- **Positions**: raw_a = Σ_k bias_{a,k} · z_k, clamped [−1, +1];
  weights w_a = raw_a / Σ|raw| (gross = 1; all-zero → flat month).
- **Hold rule**: the tilt from a vintage holds until the next vintage appears
  (editions are ~6 months apart) — one rule, no decay parameter.
- **Returns**: `close_tr` total returns, monthly. **Costs**: 15 bps × Σ|Δw|.
- **Sample**: first month with ≥2 vintages AND all four ETFs priced, → 2026-07.

## Declared robustness checks (the only additional runs)

- **R1 stale-vintage placebo**: drive the book with the PREVIOUS vintage's
  revision (one full edition stale) — the spread should degrade toward 0 if
  reaction-to-news is the mechanism.
- **R2 halves**: net mean same sign in both halves.
- **R3 crisis windows**: GFC-tail (2008-11..2009-06), COVID (2020-02..04),
  2022 reported (no bar; diversifier context).

## Verdict rules (declared)

- **CANDIDATE-ADMIT (diversifier)**: net-of-cost mean > 0 AND both halves
  same-sign AND R1 degrades vs the primary AND corr-to-combined-book ≤ 0.30
  (measured on the prod book series before any admit).
- **REJECT**: net ≤ 0, or halves flip, or R1 does NOT degrade (a result the
  placebo matches is a slow artifact, not news-reaction), or corr > 0.30.
- Between → INCONCLUSIVE, forward-track only.
No map edits, no added assets, no decay parameters after this declaration;
exploratory observations go to the post-hoc section and cannot rescue a REJECT.
