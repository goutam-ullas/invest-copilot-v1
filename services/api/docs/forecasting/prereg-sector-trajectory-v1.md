# Pre-registration — sector-trajectory-v1 (S1: industry fundamental-trajectory engine + the industry_outlook claim ledger)

**Declared 2026-08-09, BEFORE any predictor–outcome statistic was computed.**
Only schema inspection (table DDLs, row counts, flag states) preceded this
document. Parent: `feasibility-1-3y-prediction-engines-v1.md` §5-S1 (this
prereg refines its null-control wording — see §6 note — a refinement made
at declaration time, before any data was assembled). Branch:
`claude/s1-sector-trajectory-v1`. Eval: `app/evals/sector_trajectory.py`
(built after this declaration). Ledger: `app/research/
industry_outlook_ledger.py`. No governed table is written; prod access is
READ-ONLY (one extraction pipe); the claim ledger is built and tested but
NOT run against prod in this phase.

## 0. Purpose

Validate, on ~20 years of point-in-time survivorship-free history, whether
a deterministic industry fundamental-trajectory model (S1) predicts 1y/3y
industry revenue and margin outcomes BETTER than two exactly-matched
no-information nulls. If it cannot, the declared consequence (from the
feasibility study) is that the climatology/base rate becomes the official
trajectory prior — a result, not a failure. Separately, freeze the scoring
contract that turns `industry_outlook`'s quarterly 3y claims into a
resolvable forward ledger.

## 1. Data (all deterministic; no LLM anywhere in this program)

- `sharadar_sf1` (prod, read-only extraction): dimension **ARY only**
  (as-reported annual; MR* restated dims are excluded at ingest by
  design). Fields used: ticker, datekey (SEC filing date — the ONLY
  availability key), reportperiod, revenue, opinc, ebitda.
- `sharadar_tickers`: ticker → sector, industry, currency, isdelisted.
  KNOWN CAVEAT (disclosed): sector/industry labels are current-only (not
  dated); reassignments are rare; carried as a stated limitation.
- `base_rate_cohorts` (prod, read-only extraction): descriptive comparison
  only (§6).
- Extraction: ONE read-only pipe to the Fly app machine dumping the ARY
  firm-year rows + tickers + cohorts to the session scratchpad. All
  assembly logic runs locally in tested code; the pipe does SELECTs only.

## 2. Panel construction (mechanical)

- **Firm-year record:** for ticker t and fiscal year Y (calendar year of
  `reportperiod`), the ARY row with the EARLIEST datekey for that
  (ticker, FY) — the original filing; if multiple reportperiods map to the
  same calendar Y (fiscal-year changes), keep the latest reportperiod.
- **Eligibility at use-time:** currency = USD; revenue ≥ $50M in the
  reference year; opinc present for margin objects. (The $50M floor and
  USD-only rule follow the measured precedent panels in
  `economic-constraints-program-v1.md`.)
- **Industry-year pool:** P(i, Y) = Σ revenue over eligible firms of
  industry i with a FY-Y record. Aggregate margin M(i, Y) = Σ opinc / Σ
  revenue over firms with both fields.
- **Matched-set outcomes** (composition-artifact control): growth outcomes
  are computed over firms present in BOTH endpoint years:
  - G1(i, Y) = Σ_matched rev(Y+1) / Σ_matched rev(Y) − 1
  - G3(i, Y) = (Σ_matched rev(Y+3) / Σ_matched rev(Y))^(1/3) − 1
  - MED1/MED3(i, Y) = median over matched firms of the firm-level growth
  - DM1/DM3(i, Y) = M_matched(i, Y+h) − M_matched(i, Y) (percentage
    points; matched on firms with opinc+revenue in both years)
  Firms that die without a Y+h report drop from the matched set; the drop
  rate per industry-anchor is REPORTED (a disclosed survivorship bias in
  the outcome definition — treating deaths as zero would overstate
  decline; neither choice is neutral; drop-with-count is declared).
- **Industry guards at each anchor:** n_matched ≥ 20 AND max single-firm
  revenue share ≤ 0.5 (taxonomy-degeneracy guards from the measured AAPL
  case). Industries failing a guard are excluded for that anchor and
  counted. SIC-2 fallback: NOT in v1 (deferred, declared).

## 3. Anchors, PIT rule, and targets

- **Anchors:** A = Dec-31 of year Y, Y = 2004 … 2024.
- **PIT inputs:** everything the model sees is computed from ARY rows with
  `datekey ≤ A`. For each firm, the trailing FY series at A ends at the
  last FILED fiscal year (for Dec-FY firms this is typically Y−1 —
  accepted; the model never sees partial-year data).
- **Targets:** the objects of §2 at (i, Y) for h ∈ {1, 3}: G_h, MED_h,
  DM_h — i.e., growth/margin change from FY Y to FY Y+h. A target
  resolves when the FY Y+h reports exist. h=1 targets exist for
  Y ≤ 2024 − 1; h=3 for Y ≤ 2024 − 3 (realized panel through FY 2025 where
  filed).
- **Margin direction claim:** direction(DM_h) with a flat band of ±0.5pp
  (declared): expand > +0.5, contract < −0.5, else flat.

## 4. The S1 model (deterministic; ALL free parameters enumerated here)

Per industry i at anchor A, from PIT-known history only:

- Features: g1 = last-known FY pool growth; g3 = trailing 3-FY pool CAGR;
  clim_mean/clim_sd = expanding mean/SD of the industry's known FY pool
  growths (min 5 obs, else sector-level pooled climatology, else global);
  m = last-known aggregate margin; m5 = trailing 5-FY mean margin.
- **Center predictions:**
  - ĝ_h = (1 − w_h) · clim_mean + w_h · g3, with w_h ∈ {0, 0.25, 0.5,
    0.75, 1.0} selected ONCE per (object, h) on the TRAIN partition by
    minimizing pooled MAE. Same form for MED_h (its own w, features from
    the median-firm growth history).
  - D̂M_h = κ_h · (m5 − m), κ_h ∈ {0, 0.25, 0.5} train-selected (margin
    stickiness is the measured prior; κ is expected small).
- **Distributions:** quantiles {5, 10, 25, 50, 75, 90, 95} = center +
  empirical TRAIN-residual quantiles pooled across industries per
  (object, h), scaled per-industry by clip(SD_i / SD_pooled, 0.5, 2.0)
  (train residuals, min 8 obs, else scale 1.0).
- The parameter grid above is the COMPLETE search space: 5 values × 4
  growth objects (G1, G3, MED1, MED3) + 3 values × 2 margin objects = 26
  train evaluations. No other tuning of any kind.

## 5. Nulls (exactly matched to the objects)

- **N1 climatology:** center = clim_mean (margins: 0), distribution =
  expanding climatology quantiles with the same train-residual calibration
  procedure.
- **N2 persistence:** center = g3 (margins: 0 — hold), same distribution
  wrapper.
- S1, N1, N2 all receive IDENTICAL calibration treatment on the train
  partition, so the comparison isolates the center + shape information.

## 6. Descriptive comparison: base_rate_cohorts (NOT a gate)

The feasibility doc named `base_rate_cohorts` as "the null". Refinement
declared here, before any data: those cohorts are FIRM-level forward
rev_cagr distributions keyed by sector × size × growth-quintile — not
industry-POOL objects — so they are not an exactly-matched null. They are
reported as a DESCRIPTIVE third comparison (sector-level mapping, h ∈
{1, 3}), and the exactly-matched N1/N2 are the gates.

## 7. Partitions (two axes, mining-v1 conventions)

- **Industry split:** qualifying industries sorted alphabetically; odd
  positions → half A, even → half B (the mechanical rule).
- **Time split:** TRAIN = half-A industries × anchors Y ≤ 2015.
  V1 = half-A × Y ≥ 2016. V2 = half-B × Y ≥ 2016. Parameters (w, κ,
  residual quantiles, scales) are frozen from TRAIN; half-B is never
  touched before verify.

## 8. Metrics, inference, multiplicity, gates

- **Primary metric:** mean CRPS (quantile-decomposition, the house
  formula) over industry-anchor cells in the partition, per (object, h).
  Secondary: 80%-band coverage (acceptance [70, 90]%); margin-direction
  hit rate vs each null's hit rate; MAE (descriptive).
- **Inference:** paired per-cell CRPS differences (S1 − null), block
  bootstrap over ANCHOR YEARS (the independent axis; block = 1 year for
  h=1, 3 consecutive years for h=3 to absorb overlap), n_boot 4000, seed
  **20260809**, one-sided p (S1 better).
- **Family & correction:** 6 primary comparisons (3 object families
  {pool growth, median-firm growth, margin} × 2 horizons), each requiring
  S1 < N1 AND S1 < N2. Bonferroni α = 0.05/6 = 0.0083 per comparison
  (both nulls must be beaten at that level — the AND is conservative,
  declared).
- **PASS (per object×horizon):** beats both nulls at Bonferroni-α in BOTH
  V1 and V2, same direction, AND coverage within [70, 90]% in verify.
- **Overall verdicts:** S1 VALIDATED for an object×horizon that passes;
  **S1 DEAD as a predictor if fewer than 3 of 6 pass** → climatology/
  persistence becomes the declared official trajectory prior (the
  feasibility doc's pre-stated consequence). No parameter re-tuning, no
  second verify, no post-hoc object additions.
- **Power (ex ante, honesty):** verify has ~9 anchor years (h=1) / ~7
  (h=3) × ~40–80 qualifying industries per half. With year-block
  bootstrap the effective n is the anchor years; detectable CRPS
  improvements are on the order of 8–20% relative (coarse). Smaller true
  improvements will read as failures at the declared α — accepted; the
  achieved MDE per comparison is reported in the results.

## 9. The industry_outlook claim ledger (contract frozen; built, not run)

- **Machinery:** `app/research/industry_outlook_ledger.py` on the
  `theme_forward_ledger` pattern — self-bootstrapping table
  (`industry_outlook_ledger`), write-once rows, content hash = sha256 over
  the canonical claim payload, CLI `seal` / `score` / `status`.
- **What gets sealed** per (as_of_date, industry) from `industry_outlook`:
  `demand_growth_12m`, `demand_growth_3y`, `margin_direction`,
  `demand_supply_balance`, `confidence_score`, model metadata.
- **Scoring contract (frozen now):**
  - demand_growth_12m → realized G1 of the mapped industry pool (the §2
    definition), resolution at FY+1 filings (~15 months after seal);
    demand_growth_3y → realized G3 (~39 months).
  - Error metrics: absolute error; sign agreement of (claim −
    climatology) vs (realized − climatology) — i.e., did the LLM add
    directional information over the industry's own base rate; and the
    same read vs N2 persistence. Controls N1/N2 computed from the SAME
    panel machinery as S1.
  - margin_direction → the ±0.5pp banded realized direction, hit rate vs
    the always-flat null.
  - Readout floors: ≥ 30 resolved 12m claims before any verdict language;
    ≥ 30 resolved 3y claims (~2029+ given quarterly cadence).
- **Industry mapping:** `industry_outlook` uses GICS-style industry
  groups; Sharadar uses its own taxonomy. The ledger stores the claim's
  industry string verbatim plus a COMMITTED mapping table (authored once,
  in the module, before any scoring; unmappable claims are sealed but
  marked unscoreable-with-reason).
- **This phase builds + tests the machinery only.** Sealing prod vintages
  waits for merge (the branch-≠-deploy safety rule); no historical claims
  exist to seal anyway (prod has one vintage).

## 10. Determinism, artifacts, reporting

Seed 20260809; numpy-only; sorted iteration; zero LLM; zero network in the
eval (the one extraction pipe is a separate, logged step). Artifacts: the
extracted panel (scratchpad, with row counts logged in the results doc),
`mining-out`-style JSON of every (object, h, partition) statistic, and
`result-sector-trajectory-v1.md` carrying: panel construction counts,
guard exclusions, selected parameters with their train MAEs, the full
6-comparison ledger vs both nulls with CIs and achieved MDEs, coverage,
the base-rate descriptive comparison, and the verdict under §8's rules.
Casualties and passes get equal prominence. Any follow-up idea is a new
prereg.
