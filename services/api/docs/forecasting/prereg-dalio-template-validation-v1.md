# Pre-registration — Dalio template validation on the JST macrohistory panel (v1)

**Declared 2026-08-05, BEFORE the eval was run.** Companion result doc:
`result-dalio-template-validation-v1.md` (written only after this file).

## Purpose and epistemic status

Phase 2 of the Dalio-engine program (plan: `~/.claude/plans/i-want-to-build-vivid-moon.md`):
stress-test the debt-cycle templates encoded in `app/engines/macro_cycle_state.py`
against 18 countries × ~150 years (Jordà-Schularick-Taylor Macrohistory, annual,
1870–2020, CC BY-NC-SA — internal use only; crisis flags = `crisisJST` onset years).

This is **descriptive calibration of historical regularities, NOT an alpha claim
and NOT admissible validation of any trading signal.** The power audit already
established crisis-EWI claims are detectable only at AUROC ≥ ~0.87 given ~8–12
independent crisis clusters; we report AUCs with cluster-aware CIs against that
bound. Verdicts below decide how much TRUST the state engine's template priors
deserve (VALIDATED / PARTIAL / REFUTED per element), nothing more.

## Data and constructions (declared)

- Panel: `macro_reference_series` dataset `jst` (loaded 2026-08-05: 34,649 rows,
  18 countries, 14 series). Credit/GDP = `total_loans_lcu / gdp_lcu × 100`.
  Real GDP proxy = `gdp_lcu / cpi_index`. NGDP growth = yoy `gdp_lcu`.
  Debt-service proxy = credit/GDP × long_rate_pct / 100 (JST has no DSR; declared
  approximation). CPI yoy from `cpi_index`.
- Crisis events: `crisis_flag = 1` years (onset dating). Exclusions: none.
- EWI signals are computed **one-sided** (expanding window; Hamilton projection
  h=8yrs annual-adapted h=2, lags=2 for the gap variant; min 20 obs). No HP filters.
- War years 1914–1919 and 1939–1948 are reported both included and excluded
  (declared sensitivity split, chosen before results were seen).

## Tests and verdict criteria (declared)

**T1 — Archetype event study** (crisis-aligned t−5..t+7 averages vs Dalio's
numeric claims). Sub-claims and criteria:
- T1a *Credit runs up pre-crisis*: mean 3y Δ(credit/GDP) into crisis onsets >
  matched non-crisis country-year baseline, cluster-bootstrap p<0.05 → VALIDATED
  direction; report magnitude vs the "+20–25pp of GDP over ~3y" bubble-case
  marker (that marker refers to extreme cases; the panel mean may be lower
  without refuting it — report, don't force).
- T1b *Equities fall hard*: mean cumulative real equity total return t..t+2 < 0
  and worse than baseline → VALIDATED direction; report vs the "~50% average"
  severe-case claim.
- T1c *Output contracts*: mean real-GDP peak-to-trough decline within t..t+3 ≤ −2%
  → VALIDATED direction (his sample definition was >3% declines).
- T1d *Slow recovery*: median years for real GDP to regain the pre-crisis peak;
  report vs the "5–10 years" big-case claim (panel median expected lower).
- T1e *Debt/GDP rises in the bust*: mean Δ(credit/GDP) t..t+3 > 0 → VALIDATED
  (the denominator-collapse mechanism).

**T2 — Crisis EWIs** (the Schularick-Taylor/Drehmann-Juselius replication).
Signal at year t predicts crisis onset within **t+1..t+5** (declared window).
Signals: (i) 3y Δ(credit/GDP); (ii) one-sided Hamilton credit gap; (iii)
debt-service proxy 3y change. Metric: pooled AUC + 68/95% CIs from a
**country-cluster bootstrap** (resample the 18 countries with replacement,
1,000 draws, seed 12345). Criteria: AUC point ≥ 0.65 with the 95% CI excluding
0.5 → VALIDATED as a *slow risk-state*; also report against the 0.87
detectability bound (expected NOT to clear it — that is the honest point).

**T3 — Inflationary-vs-deflationary discriminator** (PARTIAL BY CONSTRUCTION:
JST lacks FX-debt share, Dalio's stated split variable). Proxy protocol:
classify each crisis by realized post-crisis inflation (max CPI yoy in t..t+3
≥ 15% → inflationary); test whether **pre-crisis current-account/GDP (3y mean)**
and **prior 10y inflation history** separate the classes (rank-sum p + AUC).
Criterion: both separate with p<0.10 → PARTIAL support for the risk-factor list;
this cannot validate the FX-debt claim itself.

**T4 — Beautiful-deleveraging condition**: over post-crisis windows t+2..t+7,
episodes with mean (NGDP growth − long rate) > 0 show falling credit/GDP vs
rising when < 0. Criterion: difference in mean Δ(credit/GDP) between the two
groups < 0 (right sign) with cluster-bootstrap p<0.05 → VALIDATED.

**T5 — Dalio 2015 10-year growth projections, out-of-sample** (the closed
window nobody has scored). Projections: the 2015 "Productivity and Structural
Reform" vintage recovered from primary/press sources (recovery in flight; if
the vintage table cannot be sourced with confidence, T5 is reported as
NOT-SCOREABLE rather than substituted). Realized: World Bank real GDP growth
CAGR 2015→latest (≥2024). Metrics vs his in-sample claims (61% within 1pp, 90%
within 2pp, corr 0.81): report MAE, share within 1pp/2pp, rank corr. Criteria:
corr ≥ 0.6 AND ≥50% within 1.5pp → VALIDATED; corr ≥ 0.4 → PARTIAL; else REFUTED.

## What cannot change after this declaration

Test list, windows, thresholds, bootstrap seed/draws, war-year sensitivity split,
and the verdict criteria above. Anything else discovered along the way goes to a
"post-hoc observations" section of the result doc, clearly labeled.
