# Pre-registration — macro-pattern-mining-v1 (atheoretical sweep of the macro data spine)

**Declared 2026-08-06, BEFORE any predictor–outcome correlation was computed.**
Only schema inspection (tables, row counts, date ranges, region lists) preceded
this document. Eval: `app/evals/macro_pattern_mining.py` (built after this
declaration). Research-only: read-only on all governed tables; the only writes
are this doc, the harness, its tests, the result doc, and scratchpad
checkpoints. Nothing is wired into any book, allocator, or sealed track.

## 0. Purpose and stance

First-principles pattern mining on the Dawo macro spine: find predictor →
future-return / future-macro relationships with high statistical relevance,
regardless of whether any theory predicts them. Atheoretical mining demands
HARSHER discipline than hypothesis testing, so this prereg mechanically
enumerates the entire search space, counts it (the multiplicity denominator),
declares train/verify splits on both time and country axes, declares
cluster-aware inference and deflated significance, and computes achievable
power per class BEFORE searching (house rule from the 2E lesson: compute the
MDE first; unpowered classes are named and not searched).

Expected outcome: mostly nulls. The deliverable is the verified-pattern ledger
either way (`result-macro-pattern-mining-v1.md`).

## 1. Data and PIT discipline

- `macro_country_series` (scratch SQLite mirror of prod, loaded 2026-08-05):
  predictors ALWAYS filtered `published_at <= anchor`. These are
  current-vintage archival series with documented publication lags — NOT true
  vintages. Any surviving pattern carries this caveat.
- `macro_expectations`: IMF WEO vintages 2008-04 → 2026-04 (35 editions, 22
  regions × {gdp_growth, cpi_inflation}). Genuinely point-in-time (each
  edition is a dated document). Known gap: no 2025-10 edition (DBnomics
  mirror casualty); the revision at 2026-04 therefore spans two editions —
  accepted as-is, mechanically.
- `macro_reference_series`: JST macrohistory (annual, 1870–2020, 18
  countries; modern reconstruction, non-PIT — discovery-grade only; CC
  BY-NC-SA, internal use only) and GPR per-country monthly (`gprc_*`).
- `market_price_daily.close_tr`: 22 country ETFs (1996-03+ for 17 of them),
  SPY/TLT/IEF/GLD/DBC. Month-end = last trading day of the calendar month.
- Class C outcomes (realized macro) are read by OBSERVATION date, not
  published_at — we are predicting the economy there, not trading it; the
  predictors remain PIT. Declared caveat: outcome series are current-vintage
  (revised) history.

## 2. Country/asset universes and the declared splits

### 2.1 Universes

- **Monthly country universe** (Classes B, C): the 22 BIS economies with
  ETFs: au be br ca ch cn de es fr gb hk in it jp kr mx my nl se sg us za,
  mapped via the `country_cycle_pod.ETF_COUNTRY` map (SPY=us, EWJ=jp, EWG=de,
  EWU=gb, EWC=ca, EWA=au, EWL=ch, EWQ=fr, EWP=es, EWI=it, EWD=se, EWH=hk,
  EWS=sg, EWN=nl, EWW=mx, EWZ=br, EWY=kr, EZA=za, EWM=my, EWK=be, FXI=cn,
  INDA=in). `ea` (euro area, no ETF) is added to Class C only.
- **JST universe** (Class D): all countries present in the scratch `jst`
  dataset (17–18; taken from the DB at run time, sorted).

### 2.2 Country split (mechanical rule, declared)

Sort region codes alphabetically; odd positions (1st, 3rd, …) → **half A
(train)**, even positions → **half B (verify)**. For the 22-country monthly
universe this yields:

- **Half A (train):** au, br, ch, de, fr, hk, it, kr, my, se, us
- **Half B (verify):** be, ca, cn, es, gb, in, jp, mx, nl, sg, za

Class C uses the same halves with `ea` appended to half B (keeps the halves
identical across classes; mechanical, declared here). Class D applies the
same sort-and-alternate rule to the JST country list at run time.

### 2.3 Time split (declared)

- **Monthly classes (B, C):** train anchors ≤ 2012-12-31; verify anchors
  2013-01-01 → last month with outcomes.
- **WEO-revision predictor family ONLY:** train ≤ 2017-12-31, verify 2018-01+.
  Rationale (declared ex ante): the vintage panel starts 2008-04, so a 2012
  cut leaves ~10 vintage events — unscreenable. This exception is prominent
  and applies to the 4 revision predictor-variants only.
- **Class D (JST):** train years 1870–1945; verify years 1946–2020.
- War years excluded from Class D outcomes AND predictor anchors:
  1914–1919 and 1939–1948 inclusive (market closures / unreliable returns).

### 2.4 The train partition and the two verify reads

- **TRAIN** = half-A countries × train time. The sweep runs here ONLY.
- **V1 (held-out time)** = half-A countries × verify time.
- **V2 (held-out countries)** = half-B countries × verify time.
- Graduation requires surviving BOTH V1 and V2 (§6). Half-B × train-time is
  reported descriptively for graduates only (it shares time shocks with
  train; it is not a gate).

## 3. The hypothesis space (mechanical enumeration)

### 3.1 Predictor base series

**Monthly, per country (Classes B and C):**

| # | Series | Freq | Coverage |
|---|--------|------|----------|
| 1 | bis:cpi_yoy | M | 23 economies, some to 1914 |
| 2 | bis:policy_rate | M | 22, some to 1945 |
| 3 | bis:credit_gap_bis | Q | 23, 1957+ |
| 4 | bis:dsr_private | Q | 21, 1999+ |
| 5 | bis:tc_private_pgdp | Q | 23, 1947+ |
| 6 | bis:tc_govt_pgdp | Q | 22, 1947+ |
| 7 | bis:tc_households_pgdp | Q | 23, 1947+ |
| 8 | bis:tc_nfc_pgdp | Q | 23, 1947+ |
| 9 | gpr:gprc_<iso3> | M | 21 of 22 (no Singapore), 1900+ |

Quarterly series enter the monthly grid as a PIT step function: for each
month-end anchor t, the latest observation with published_at ≤ t.

GPR availability convention (declared at implementation time, still before any
sweep): `macro_reference_series` has no published_at column; the GPR month-m
value is treated as available from month-end(m) + 1 month (conservative — the
index is actually released within days of month end; no vintage archive
exists, so this is current-vintage with the standard caveat).

**WEO revision family (2 series, per country, PIT):** for anchor t, let v =
latest vintage ≤ t and v_prev = the preceding vintage; target year Y =
calendar year(t) + 1; revision = value(v, country, subject, Y) − value(v_prev,
country, subject, Y), for subject ∈ {gdp_growth, cpi_inflation}; z-scored by
the country's expanding history of its own past revisions (ddof=1, min 6
prior events; else undefined). This is the P6-B revision convention extended
per-country.

**Annual, per country (Class D, derived from JST):**

| # | Series | Definition |
|---|--------|------------|
| 1 | credit_gdp | total_loans_lcu / gdp_lcu |
| 2 | money_gdp | broad_money_lcu / gdp_lcu |
| 3 | public_debt_pgdp | as-is |
| 4 | cpi_yoy | cpi_index yoy % |
| 5 | short_rate | short_rate_pct |
| 6 | long_rate | long_rate_pct |
| 7 | term_spread | long_rate_pct − short_rate_pct |
| 8 | house_price_real | house_price_index / cpi_index |
| 9 | ca_gdp | current_account_lcu / gdp_lcu |
| 10 | equity_tr_real_1y | equity_total_return − cpi_yoy (trailing) |

### 3.2 Transforms (the declared menu, applied uniformly)

Monthly (annual analog in parentheses):

- **T1 level_z** — expanding own-history z-score, min 36 monthly obs (20
  annual), ddof=1; undefined if σ=0.
- **T2 chg** — 12-month change x_t − x_{t−12} (annual: 3-year change).
- **T3 accel** — chg_t − chg_{t−12} (annual: chg3_t − chg3_{t−3}).
- **T4 pctile** — expanding own-history percentile rank in [0,1], min 36
  obs (20 annual).
- **T5 xz** — cross-country z at each date over countries reporting
  (≥6 monthly, ≥5 annual; else undefined at that date).

The WEO revision series use exactly ONE transform (the expanding-σ revision z
defined above): revisions are already innovations; differencing innovations
has no hypothesis. Declared here, before any sweep.

### 3.3 Lags

ℓ ∈ {0, 3} months for monthly predictors ({0, 1} years for annual):
the predictor is the PIT grid value at t − ℓ. Lag 0 is the primary
(published_at already encodes availability); lag 3 (1y) tests delayed
diffusion.

### 3.4 Outcomes

- **Class B — cross-country equity returns:** cross-sectional next-h total
  return of the country ETFs (USD, close_tr), h ∈ {1m, 3m}. The statistic is
  a per-date cross-sectional rank correlation, so absolute vs relative
  returns are equivalent; the claim is inherently RELATIVE (country
  selection). FX exposure is embedded in the investable object — disclosed.
- **Class C — realized macro outcomes:** Δcpi_yoy(t → t+3m) and
  Δpolicy_rate(t → t+3m), by observation date. Predictor–outcome pairs where
  the predictor's base series equals the outcome series are flagged
  `self_AR` ex ante (persistence/mean-reversion of the series itself — a
  known mechanic, not a discovery; they remain in the family count).
- **Class D — JST annual returns:** next-calendar-year real equity total
  return ((1+eq_tr)/(1+cpi_yoy)−1) and real bond total return, cross-country.

### 3.5 The count (multiplicity denominator)

- Monthly predictor-variants: 9 series × 5 transforms × 2 lags = 90, plus
  2 revision series × 1 transform × 2 lags = 4 → **94**.
- **Class B:** 94 × 2 horizons = **188** tests.
- **Class C:** 94 × 2 outcomes = **188** tests.
- **Class D:** 10 series × 5 transforms × 2 lags = 100 × 2 outcomes =
  **200** tests.
- **Enumerated family: m = 576.** Tests failing the computability floor
  (§5.4) are reported `NOT_COMPUTABLE` and excluded from the FDR denominator;
  the realized computed count is reported in the results.

## 4. Classes considered and EXCLUDED on power (declared, with the math)

**Class A — US time-series predictors → US cross-asset returns (SPY/TLT/IEF/
GLD/DBC, 1/3/12m) — NOT SEARCHED.** The statistic would be a per-asset
monthly Spearman correlation. Train n ≈ 200 months (≤ 125 for TLT/GLD/DBC).
SE(ρ) ≈ 1.03/√n × ~1.2 persistence inflation ≈ 0.085–0.11. Even at RAW
α=0.05 two-sided with 80% power, MDE ≈ 2.80 × 0.085 ≈ **0.24 monthly
correlation** (≈ 5.8% monthly R²) — beyond any plausible macro-predictor
effect (the celebrated in-sample predictors of the literature run |ρ| ≈
0.05–0.15 and mostly fail out of sample); under any multiplicity deflation
the threshold rises to ≈ 0.4. Power at plausible effects is ≈ zero. Searching
this class can only produce false positives or nulls, so per the
power-before-threshold house rule it is excluded. (The one powered cross-asset
formulation — event-based reaction to WEO revisions with a stale placebo —
is already banked as `macro_revision:v1` and is not re-run.)

**12-month horizons (all monthly classes) — NOT SEARCHED.** At h=12m the IC
series has ~11/12 window overlap; effective train sample ≈ 17 independent
blocks; SE(mean IC) ≈ 0.32/√17 ≈ 0.078 before persistence inflation → MDE ≥
0.27 mean IC at deflated thresholds. Unpowered; excluded. Graduated 1m/3m
survivors MAY be re-read at 12m descriptively (labeled, no gate).

## 5. Statistic, inference, and the train screen

### 5.1 The statistic

For each test (predictor-variant × outcome × horizon) and each anchor date t
in the partition: cross-sectional Spearman rank correlation IC_t between
predictor values and outcomes across countries reporting both (≥6 countries
monthly, ≥5 annual; else that date is skipped). The test statistic is the
mean IC over partition anchors. This construction collapses the country
dimension to one number per date — country-cluster correlation cannot
inflate the effective sample; the remaining dependence is temporal.

### 5.2 Cluster-aware inference (time)

Circular moving-block bootstrap over the IC time series: block length L = 6
anchors for monthly classes (≥ 2× the 3m overlap), L = 3 for annual.
n_boot = 4000, numpy `default_rng(20260806)`, deterministic ordering.
Two-sided bootstrap p = 2 × min(frac(mean* ≤ 0), frac(mean* ≥ 0)), clipped
to [1/n_boot, 1]. 95% CI = percentile. SE = std of bootstrap means.

### 5.3 Deflated significance (declared: FDR)

**Benjamini–Hochberg FDR at q = 0.05, applied ONCE over the pooled family of
ALL computed train tests across classes B, C, D jointly.** Bonferroni over
m=576 is reported alongside as the conservative reference. Rationale for FDR
(declared): with 576 enumerated tests, Bonferroni's α ≈ 8.7e-5 puts the MDE
above plausible effect sizes for every class (§7); BH-FDR trades a controlled
false-discovery fraction among survivors for achievable power, and the
one-shot two-axis verify stage (§6) is the primary protection against a
train-stage false discovery graduating.

### 5.4 Additional train-screen gates (all declared)

- **Effect floor:** |mean IC| ≥ 0.05 (monthly), ≥ 0.08 (annual). Below-floor
  tests cannot survive even if significant (economic-materiality floor).
- **Computability floor:** ≥ 100 valid train ICs for monthly tests (≥ 36 for
  the WEO-revision family), ≥ 30 for annual; else `NOT_COMPUTABLE`.
- **Train survivor** = passes FDR AND the effect floor AND computability.

## 6. The verify protocol (one shot)

Survivors are re-read ONCE each on:

- **V1** = half-A countries × verify time,
- **V2** = half-B countries × verify time,

with the SAME statistic and bootstrap. Pass rule per axis: sign(mean IC) ==
sign(train mean IC) AND one-sided bootstrap p ≤ 0.05 in the train-established
direction. **GRADUATED** requires passing BOTH axes. Anything else is a
casualty, reported with its verify statistics (`VERIFY_FAIL_V1` /
`VERIFY_FAIL_V2` / `VERIFY_FAIL_BOTH`). No re-runs, no spec edits after the
verify read; this document freezes the spec.

Under the null, a train survivor's chance of a lucky graduation ≈ 0.05 ×
0.05 ≈ 0.0025 per survivor (the two axes share the verify time window, so
this is an approximation, disclosed); with S survivors the expected false
graduations ≈ 0.0025·S — reported against the realized S.

## 7. Achievable power (computed BEFORE the sweep)

Null σ(IC_t) ≈ 1/√(n_countries − 1): ≈ 0.316 at 11 countries, ≈ 0.35–0.38 at
8–9 (JST halves). Persistence inflation on SE(mean) taken at ~1.2 (the
bootstrap measures it; these are planning numbers).

| Class | Partition n (ICs) | SE(mean IC) ≈ | MDE @ raw α=.05 | MDE @ Bonferroni m=576 |
|-------|-------------------|---------------|-----------------|------------------------|
| B h=1m train | ~200 | 0.027 | 0.075 | 0.13 |
| B h=3m train | ~200 (n_eff ~67) | 0.046 | 0.13 | 0.22 |
| C (3m) train | ~160 (n_eff ~55) | 0.051 | 0.14 | 0.24 |
| D (1y) train | ~50–56 | 0.059 | 0.17 | 0.28 |
| B h=1m verify (per axis) | ~163 | 0.030 | 0.074 (one-sided) | — |
| D verify (per axis) | ~65–75 | 0.051 | 0.13 (one-sided) | — |

Reading (declared): Class B h=1m is powered for mean cross-sectional ICs ≳
0.08–0.13 — the range where real cross-country factors live (momentum/carry
run ~0.05–0.12, so only the upper half of that range is reachable; findings
near the floor will be reported as under-powered-suggestive, not graduated,
if they miss the FDR bar). Classes B h=3m, C, and D are powered ONLY for
coarse effects (mean IC ≳ 0.15–0.25); they are searched with that stated
limitation. The realized BH threshold and per-test achieved MDE (=(z_BH +
0.8416) × SE_boot) are reported in the results.

## 8. Overlap with already-tested hypotheses (disclosed exclusions)

Not re-run, and not claimable as discoveries here:

1. The `country_cycle:v1` composite (easing+credit-cool+inflation-cool
   top3/bottom3 book) — REJECTED 2026-08-05. Individual series×transform ICs
   computed here are a different, finer-grained question; any survivor
   resembling that composite's components will cite the reject.
2. `macro_revision:v1` (US revision z × All-Weather cross-asset map) —
   CANDIDATE-ADMIT, banked. The per-country revision → cross-country equity
   IC tested here is the multi-region cross-SECTIONAL claim — new, and
   explicitly flagged as feeding the (separate, future) multi-region sleeve
   declaration if it survives.
3. Crisis EWI classification (credit-gap/DSR → crisis AUC) — done (AUC 0.62,
   covariate-only). This sweep tests RETURNS, not crisis labels.
4. JST Dalio-template event studies — done. This sweep is a general
   predictor→return scan, not template validation.

## 9. Redundancy and mechanism screens (graduates only, descriptive)

For each GRADUATED pattern:

1. **Momentum redundancy:** residualize predictor ranks on trailing-12m
   return ranks per date (rank OLS); recompute the IC. If the residual IC
   loses > 60% of magnitude or its full-sample bootstrap p rises above 0.05
   → label `REDUNDANT-momentum`.
2. **Carry redundancy:** same procedure against policy_rate level ranks →
   `REDUNDANT-carry`.
3. **Stale placebo (house convention):** predictor staled +6 months beyond
   its lag. Unchanged effect ⇒ slow-artifact/risk-premium reading; collapsed
   effect ⇒ news-reaction reading. Descriptive, not a gate.
4. **Book correlation:** correlation of the pattern's monthly IC-weighted
   long–short paper series to SPY and (where computable locally) to the
   fund's combined book — descriptive context for any future candidacy.

## 10. Reporting rules

- The result doc carries the FULL ledger: every enumerated test with its
  status ∈ {NOT_COMPUTABLE, NULL, FLOOR_FAIL, TRAIN_SURVIVOR + verify
  outcome, GRADUATED, GRADUATED(self_AR)} and train/verify mean ICs, CIs,
  p-values. Casualties are reported with the same prominence as survivors.
- No post-hoc spec changes, no parameter tuning, no second verify reads. A
  follow-up idea prompted by these results is a NEW prereg.
- Graduated findings (if any) get an honest post-hoc mechanism paragraph
  (labeled post-hoc), the PIT/current-vintage caveat, and a joint
  family-size-corrected FORWARD candidacy prereg as a separate document —
  with NO wiring into any book or allocator.

## 11. Determinism and artifacts

Seed 20260806 everywhere; sorted iteration; numpy-only compute; zero LLM
calls; zero network calls (scratch SQLite only). Checkpoints: per-class JSON
under the session scratchpad (`mining_ckpt_*.json`). Harness:
`app/evals/macro_pattern_mining.py`; tests:
`tests/test_macro_pattern_mining.py`; results:
`docs/forecasting/result-macro-pattern-mining-v1.md`.
