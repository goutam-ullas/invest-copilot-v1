# Pre-registration — macro-unpriced-leading-v1 (which public macro data has the consensus NOT priced in?)

**Declared 2026-08-06, BEFORE any predictor–outcome correlation was computed.**
Successor to `prereg-macro-pattern-mining-v1.md` (its casualties and power
exclusions stand). Research-only; read-only on all governed tables; writes
limited to eval/tests/docs/scratch.

## 0. The operationalization (why this design and not a return scan)

The goal — leading indicators not yet priced in, across instruments — cannot
be tested as "series → asset returns" at our power budget (mining-v1 §4:
the monthly time-series class is unpowerable; its cross-country equity class
produced 188 tests and zero OOS survivors). What IS testable:

**A public series X "is not priced in" if, at the moment a consensus vintage
is published, X predicts the consensus's own NEXT revision.** Rational
forecasts are a martingale — revisions should be unforecastable from public
information. Any X that forecasts revisions is information the consensus
demonstrably hasn't absorbed. The tradable-instrument relevance then comes
by CHAINING two links: X → future revision (this program) × revision → asset
reaction (`macro_revision:v1`, CANDIDATE-ADMIT, placebo-verified, SPY/TLT/
GLD/DBC). No direct X→return claim is made or tested here.

Known prior art declared up front: consensus under-revision/stickiness
(Nordhaus; Coibion–Gorodnichenko) predicts that the PAST revision forecasts
the next one. That predictor is included and pre-flagged **KNOWN-MECHANICS**
— if it graduates it is a calibration of a known effect, not a discovery —
and every other graduate is additionally screened for being subsumed by it.

## 1. Data

- `macro_expectations`: WEO vintages 2008-04 → 2026-04 (35 editions; 2011-10
  and 2025-10 missing — consecutive-vintage pairs spanning those gaps are
  included mechanically and disclosed). Each edition carries targets Y−1…Y+5.
  Genuinely PIT.
- Predictors: the mining-v1 monthly PIT grids (`macro_country_series` with
  published_at ≤ anchor; GPR with the +1-month convention). Same 22-country
  universe and country halves as mining-v1 (declared rule, unchanged).

## 2. Events, anchor, outcome

- **Events:** vintages v_k, k = 1..K, that have BOTH a predecessor v_{k−1}
  and a successor v_{k+1} in the panel (usable: 2008-10 … 2025-04, ~33).
- **Info anchor** for v_k: the month-end of the vintage's publication month
  (vintages publish mid-month, so v_k itself and all spine data published by
  that month-end are public at the anchor).
- **Target year:** Y_k = calendar year(v_k) + 1.
- **Outcome O1 (the gate):** next_revision = value(v_{k+1}, c, s, Y_k) −
  value(v_k, c, s, Y_k), per country c and subject s ∈ {gdp_growth,
  cpi_inflation}.
- **Corroboration O2 (graduates only, descriptive, no multiplicity charge):**
  eventual_error = realized(Y_k) − value(v_k, Y_k), where realized(Y) := the
  value for target Y carried by the earliest vintage dated ≥ Y+1-03-01
  (falling back to later vintages if absent) — the "as-then-known actual",
  self-contained in the panel.

## 3. Predictors (mechanical, counted)

Per country, evaluated on the PIT grid at the info anchor:

| # | Predictor | Transform(s) |
|---|-----------|--------------|
| 1–16 | the 8 BIS series (cpi_yoy, policy_rate, credit_gap_bis, dsr_private, tc_private/govt/households/nfc_pgdp) | {chg (12m), accel} |
| 17–18 | gprc | {level_z, chg} |
| 19 | past_revision = value(v_k, Y_k) − value(v_{k−1}, Y_k) | raw (KNOWN-MECHANICS flag) |

19 predictors × 2 subjects × 1 gated outcome = **family m = 38 tests.**
(Transform menu narrowed from mining-v1's five to changes/acceleration by
design: a LEADING indicator is a flow claim; levels were adjudicated in v1.
gprc keeps level_z because shocks-vs-own-history is its natural reading.
Declared here, before any sweep.)

## 4. Statistic, inference, splits, screens

- Per event: cross-sectional Spearman IC across countries with both values
  (≥6 countries, else the event is skipped). Test statistic: mean IC over
  the partition's events.
- Circular block bootstrap over the event sequence, **L = 2 events**
  (adjacent vintages share information), n_boot = 4000, seed **20260807**.
  Two-sided bootstrap p in train; one-sided in the train direction at verify.
- **Country split:** the mining-v1 halves verbatim (A: au br ch de fr hk it
  kr my se us; B: be ca cn es gb in jp mx nl sg za).
- **Time split:** train events = vintages ≤ 2019-12-31 (~22); verify events
  ≥ 2020-01-01 (~11). Declared caveat: the verify window opens with the
  April-2020 COVID vintage — the largest revisions in the panel; mechanical
  inclusion, no exclusions.
- **Train screen:** BH-FDR q = 0.05 over the m = 38 computed tests + effect
  floor |mean IC| ≥ 0.10. Computability floor: ≥ 14 valid train events.
- **Verify (one shot):** V1 = half A × verify events; V2 = half B × verify
  events. Graduate = same sign as train AND one-sided p ≤ 0.05 on BOTH.
  The past_revision predictor graduates as GRADUATED_KNOWN.
- **CG-subsumption screen (graduates only, labeled, not a gate):**
  residualize the graduate's ranks on past_revision ranks per event and
  recompute. Retains ≥40% of |mean IC| with p ≤ 0.05 → **INCREMENTAL**;
  else **CG-SUBSUMED** (it proxies stickiness rather than new information).
- **O2 corroboration (graduates only):** same-sign read on eventual_error.

## 5. Achievable power (computed before the sweep)

Null σ(IC) per event at ~11 countries ≈ 0.316; persistence factor ~1.15.

| Partition | n events | SE(mean IC) | MDE |
|---|---|---|---|
| Train (half A) | ~22 | ≈ 0.077 | 0.22 raw α / ~0.27 at a realistic BH threshold (80% power) |
| V1, V2 (each) | ~11 | ≈ 0.11 | ≈ 0.27 one-sided per axis |

**This program can only detect LARGE under-reaction effects (mean |IC| ≳
0.25–0.3).** That is accepted and is the point: only coarse, strong
stickiness/leading effects are worth acting on at this sample size. Smaller
true effects will die at verify and be reported as casualties or nulls —
they are not recoverable by re-runs (one-shot rule).

Excluded on power (declared): US-only single-country revision prediction
(n≈33 time-series events, no cross-section — MDE > 0.4); any direct
X→asset-return formulation (stands from mining-v1 §4).

## 6. Overlap with prior work (disclosed)

- Mining-v1 used revisions as PREDICTORS (of returns and macro outcomes);
  here revisions are the OUTCOME. No test is repeated.
- The mining-v1 casualty `C|weo:rev_gdp → Δpolicy` (regime sign-flip) is a
  warning noted for interpretation, not a tested claim here.
- `macro_revision:v1` (banked) is the second hop of the chain and is not
  re-run or modified.

## 7. Graduation consequences (declared in advance)

- Zero graduates → the result stands as evidence that the consensus path
  absorbs the spine's flow information within one vintage cycle; the program
  ends (no re-mining of the same family).
- ≥1 INCREMENTAL graduate → a joint forward-candidacy declaration (one doc,
  family-corrected) for a predicted-revision composite read against the
  BANKED revision→asset map — as a paper/shadow read only. No wiring, no
  book, no allocator changes under this prereg.
- GRADUATED_KNOWN alone (CG stickiness confirms, nothing incremental) → the
  calibration is recorded for the expectations engine's discounted-path
  module; no trading claim.

## 8. Reporting and determinism

Full ledger (all 38 tests, train/verify stats, casualties with equal
prominence) → `result-macro-unpriced-leading-v1.md` + JSON artifacts.
Numpy-only, zero LLM, zero network, scratch SQLite only; sorted iteration;
seed 20260807. Harness: `app/evals/macro_unpriced_leading.py` (reuses the
mining-v1 primitives); tests: `tests/test_macro_unpriced_leading.py`.
