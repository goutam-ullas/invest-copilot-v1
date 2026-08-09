# Pre-registration — theme-branches-v1 (T1: branch-structured themes + fundamental claims + deterministic states)

**Declared 2026-08-09, before any T1 statistic or claim was computed.**
Parent: `feasibility-1-3y-prediction-engines-v1.md` §5-T1 and §(e). Module:
`app/research/theme_branch_ledger.py`. The SEALED selection ledger
(`theme-forward-ledger-preregistration.md`, kill 2028-01-27) is neither
duplicated nor amended; this program makes NO return claims.

## 1. Scope of v1 (declared)

- **Machinery** for all of T1 (branch objects, milestone ledger,
  fundamental claims, deterministic states) + the **AI theme's complete
  branch set** as the worked example. Branch sets for the other 9 sealed
  themes are FUTURE dated additions (authored-once-in-code, append-only,
  never retro-edited) — each addition's commit date is its birth date.
- **Forward-only discipline:** authored content (branches, milestones,
  priors, likelihood ratios) is judgment content — it is NEVER evaluated
  against history (the cutoff rule). Deterministic states are data-only
  and may be computed historically as monitor-grade descriptives.

## 2. Branch objects and milestones

Per theme: 2–4 branch theses, each {branch_id, thesis, cascade_deltas
(industry, direction ±, magnitude 1–3, hop), prior_odds}. Milestones are
binary claims: {id, statement, due date, resolver, authored p_true,
likelihood ratio LR}. Resolvers: **deterministic** (a frozen rule over the
Sharadar panel — e.g., aggregate FY capex growth of a committed ticker
list) or **documented-manual** (resolved by hand with an evidence string
recorded in the row; marked as such forever).

- **The calibration record (gate-bearing over time):** authored p_true
  values are Brier-scored as milestones resolve; readout floor ≥20
  resolved milestones before any verdict language about authoring skill.
- **Branch probabilities are DERIVED, monitor-grade:** odds(H1:H2) start
  at prior_odds and multiply by LR (resolved TRUE) or 1/LR (FALSE);
  renormalized to a probability for display. No gate ever consumes them.

## 3. Fundamental claims (all 10 sealed themes; deterministic)

Per theme and h ∈ {1, 2, 3}: **"the sealed `llm_selected` basket's
matched-set revenue growth from base FY2025 to FY2025+h exceeds that of
its control pool."** Control pool = all USD Sharadar firms ≥$50M revenue
in the SAME Sharadar industries as the basket members, excluding basket
members (the sealed ledger's industry-peer rule, reconstructed
deterministically — the artifact stores the control universe as
count+hash only). Matched-set growth per the S1 panel definitions
(`sector_trajectory.matched_stats`; basket floor: ≥5 matched members,
else unscoreable-with-reason). Write-once seals; resolutions 2027–2029;
readout = hit rate vs the 50% coin null at ≥15 resolved claims,
binomial test, descriptive before that. These are COMPREHENSION-of-
fundamentals claims — explicitly not selection-alpha claims (the sealed
return ledger arbitrates selection separately).

## 4. Deterministic states (monitor-grade; definitions frozen)

Per theme, computable at any FY from the extended panel (capex, ncfo,
marketcap, ev, ps fields; supplementary read-only extraction):
- `capex_growth`: basket aggregate capex YoY.
- `capex_to_ocf`: basket aggregate capex / aggregate operating cash flow.
- `rev_growth`: basket matched-set revenue growth YoY.
- `capex_conversion`: rev_growth(FY) − capex_growth(FY−1) (is last year's
  capex showing up as revenue).
- `valuation_spread`: median basket P/S − median control-pool P/S.
No gates, no signals: these are the hype-phase covariates (the Ben-David
mechanism) accruing a labeled record; any future gate-bearing use is a
new declaration.

## 5. The AI worked example (authored now, frozen at commit)

Branches: **H1 inference-supercycle / broad adoption** vs **H2
capex-bubble / unclear end-use** (prior odds 1.0 — neutral; the record
does the talking). Hyperscaler proxy list (committed): MSFT, GOOGL,
AMZN, META, ORCL. Milestones (id / statement / due / resolver / p_true /
LR) are enumerated in the module's `BRANCH_SETS` and are part of this
declaration by reference; they mix deterministic capex/revenue rules
(resolvable from the panel at FY+1 filings) with two documented-manual
disclosure milestones. Cascade deltas per branch are committed alongside
(H1: semis/software-infra/utilities/datacenter-REITs positive; H2:
semis negative with order-book lead, utilities delayed negative,
hyperscaler-margin relief positive).

## 6. Determinism, artifacts, reporting

Write-once content-hashed rows (the house sealing pattern) in
self-bootstrapping research tables; zero LLM at runtime (authored content
is frozen text in code); prod sealing waits for merge. Milestone
resolutions and claim scorings append to
`result-theme-branches-v1.md`-series docs as they mature; the first
fundamental-claim resolutions land 2027 (h=1), the AI milestone set
resolves 2027–2028.
