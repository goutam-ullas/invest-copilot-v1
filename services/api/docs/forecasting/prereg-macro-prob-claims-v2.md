# Pre-registration — macro-prob-claims-v2 (M1: multi-year contraction-probability claims)

**Declared 2026-08-09, BEFORE any calibration statistic was computed.**
Parent: `feasibility-1-3y-prediction-engines-v1.md` §5-M1. This is a NEW
claim family under a NEW `model_version` — the v1 track
(`prereg-macro-prob-claims-v1.md`) is frozen and untouched; both accrue.
Eval: `app/evals/macro_prob_claims_v2.py` (built after this declaration).
Claim writer: `app/engines/macro_prob_claims_v2.py` (new file, additive;
prod sealing waits for merge). Research-only otherwise; all data local
(JST / WEO / BIS spine mirrors).

## 0. Purpose and the honest form

The feasibility study fixed M1's honest form: horizon-indexed CALIBRATED
PROBABILITIES, never regime calls. This prereg freezes the v2 family:

**Claim:** at an anchor (end of calendar year Y for the historical
calibration; monthly at the current anchor once live), for country c and
horizon h ∈ {1, 2, 3} years: **P(at least one real-GDP contraction year in
Y+1 … Y+h)**. A contraction year is a calendar year with real GDP growth
< 0. (The feasibility doc's "recession within 12/24/36m" is hereby mapped
to calendar-year contraction — the only outcome deterministically
resolvable cross-country from the spine's own data: NBER-style dating
exists only for the US, and this program will not import undated judgment
labels.)

## 1. Data and outcome definitions

- **Deep panel (JST, discovery-grade, non-PIT reconstruction — declared):**
  real GDP growth = Δ(gdp_lcu / cpi_index) yoy, 18 countries, 1870–2020.
  War years 1914–1919 and 1939–1948 are excluded from anchors AND from
  outcome windows (house convention). Gauge: credit_gdp =
  total_loans_lcu/gdp_lcu, 3-year change (the Phase-2 validated EWI axis,
  AUC 0.62, covariate-grade).
- **Modern panel (PIT):** outcomes from the WEO vintage panel — realized
  growth for target year T := the value carried by the earliest vintage
  dated ≥ T+1-03-01 (the established convention); 22 regions, targets
  2007–2025. Gauge: BIS `tc_private_pgdp` 3-year change, `published_at ≤
  anchor` (true PIT). Anchors: Dec-31 2008…2022 (h=3 needs targets ≤2025).

## 2. The claim rule (frozen; ALL free parameters enumerated)

For country c, anchor year Y, horizon h:

- **P0 climatology:** the country's own expanding-history frequency of
  ≥1-contraction-in-next-h (computed over all its non-war anchor years
  strictly before Y; min 20 observations, else the pooled all-country
  expanding frequency).
- **Gauge bucket:** credit Δ3y percentile within the POOLED expanding
  history of past country-years (strictly before Y): LOW (<1/3), MID,
  HIGH (≥2/3). Missing gauge → MID (declared neutral).
- **P1 conditional:** pooled expanding frequency of the outcome given the
  bucket (all countries, years < Y; min 30 obs per bucket, else P0).
- **Blend:** P = (1−λ_h)·P0 + λ_h·P1, λ_h ∈ {0, 0.25, 0.5, 0.75, 1.0}
  selected ONCE per horizon on the TRAIN partition by mean Brier. That
  grid is the complete search space (15 evaluations).
- Probabilities clipped to [0.02, 0.98] (declared; avoids degenerate
  log-type pathologies in reporting only — Brier is the metric).

## 3. Partitions (S1 conventions)

- **Country split:** JST countries sorted alphabetically, odd → half A,
  even → half B.
- **TRAIN** = half A × anchors ≤ 1965. **V1** = half A × 1966–2017 (last
  anchor with h=3 resolvable in JST). **V2** = half B × 1966–2017.
- **V3 (modern, PIT, out-of-source):** all 22 WEO regions × anchors
  2008–2022, using λ_h frozen from JST train and expanding statistics
  built from the modern panel itself (2007+) seeded with nothing from
  JST — a genuinely independent read, but SMALL (≤15 anchors); declared
  SECONDARY: reported with CIs, not a gate.

## 4. Metrics, inference, gates

- **Primary metric:** mean Brier of P vs the binary outcome; skill =
  Brier(climatology P0) − Brier(P) (positive = the gauge blend adds
  information).
- **Inference:** paired per-cell Brier differences, block bootstrap over
  anchor YEARS (block = h consecutive years to absorb window overlap),
  n_boot 4000, seed **20260810**, one-sided p (blend better).
- **Family & gate:** 3 horizons; Bonferroni α = 0.05/3 = 0.0167. PASS per
  horizon = positive skill at α in BOTH V1 and V2. Calibration reported
  (not gated): expected calibration error (ECE, 10 equal-width bins) for
  both P and P0 on every partition.
- **Declared consequence:** horizons that FAIL ship as **climatology-only
  claims** (λ=0). Climatology itself is not on trial — it is the claim
  floor; its ECE is reported so the calibrated-band quality is on the
  record. A FAIL therefore does not kill M1; it fixes the v2 family at
  its humble form (exactly the S1 outcome pattern).
- **Power honesty:** V1/V2 have ~47 usable anchor years × ~9 countries;
  with year-blocking, effective n ≈ 45 → detectable Brier-skill on the
  order of 0.005–0.015 (coarse). V3 has ≤15 anchors — descriptive.

## 5. The forward claim writer (built now, sealed post-merge)

`app/engines/macro_prob_claims_v2.py` (new file): monthly at the current
anchor, per region with fresh PIT gauge data: emit the three claims with
`model_version='macro_prob_claims:v2-contraction'`, center/λ per this
prereg (λ = the train-selected values, frozen in code), write-once
content-hashed rows into the EXISTING `macro_prob_claims` table (its
schema is claim-shape-agnostic; v1 rows untouched; the v1 readout floors
do not apply to v2 — v2's floor: **≥40 resolved claims per horizon**
before verdict language, expected ~2029 for h=1). Resolution: target
years fully elapsed AND realized value available by the established
vintage convention. No scheduler wiring in this phase.

## 6. Determinism, artifacts, reporting

Seed 20260810; numpy-only; zero LLM; zero network; local scratch DB only.
Results → `result-macro-prob-claims-v2.md` + JSON artifact: selected λ_h
with train Briers, the 3-horizon gate table (V1/V2, skill, CI, p), ECE
tables, V3 modern read, and per-country descriptives. Casualties and
passes get equal prominence; no re-tuning after the verify read.
