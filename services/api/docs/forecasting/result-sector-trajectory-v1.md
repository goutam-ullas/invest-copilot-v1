# Result — sector-trajectory-v1: 0/6 PASS. S1 is DEAD as a predictor; CLIMATOLOGY is the official industry trajectory prior.

**Run 2026-08-09** under `prereg-sector-trajectory-v1.md` (declared first,
commit `49b42eb9`). Eval: `app/evals/sector_trajectory.py` (6 tests green
incl. an end-to-end planted AR(1) recovery, PIT-exclusion, guard, and exact
verdict-rule tests). Data: one read-only prod extraction (175,768 Sharadar
ARY firm-years 1995–2025 + 17,766 tickers + 26,194 base-rate cells) to the
session scratchpad; zero LLM; fully deterministic (seed 20260809). Artifact:
`artifacts/sector-trajectory-v1-final.json`.

## The declared read

| | |
|---|---|
| Qualifying industries (guards: n≥20 matched, max share ≤0.5, USD, $50M floor) | **71 of 152** |
| Cells (industry × anchor × object × horizon) | 5,824 (train 1,747; V1 1,221; V2 1,189) |
| Train-selected parameters | growth objects: **w = 0.25** (all four); margins: κ=0 (h1), κ=0.25 (h3) |
| Verdict under §8 rules | **0 of 6 PASS → `s1_dead: true`** |
| Declared consequence (feasibility doc + prereg §8) | **Climatology — the industry's own expanding-history distribution — becomes the official trajectory prior** |

## The anatomy (verify partitions; ΔCRPS = S1 − null, negative = S1 better; Bonferroni α = 0.0083)

| Object | Partition | vs N1 climatology | vs N2 persistence | 80% coverage |
|---|---|---|---|---|
| G (pool growth) h=1 | V1 | +0.0011 p=0.85 | **−0.0074 p=0.013** | 0.782 |
| | V2 | +0.0010 p=0.88 | **−0.0102 p=0.0003** | 0.791 |
| G h=3 | V1 | −0.0005 p=0.31 | **−0.0056 p=0.033** | 0.669 |
| | V2 | −0.0017 p=0.16 | −0.0075 p=0.051 | 0.730 |
| MED (median firm) h=1 | V1 | +0.0007 p=0.83 | **−0.0049 p=0.030** | 0.714 |
| | V2 | +0.0008 p=0.86 | **−0.0082 p=0.003** | 0.748 |
| MED h=3 | V1 | −0.0005 p=0.24 | **−0.0036 p=0.011** | 0.727 |
| | V2 | −0.0017 p=0.085 | **−0.0054 p=0.036** | 0.791 |
| DM (margin) h=1 | V1/V2 | ±0.0000 p=1.0 (κ=0 ⇒ S1 ≡ nulls) | same | 0.62 / 0.74 |
| DM h=3 | V1 | +0.018 p=0.56 | +0.018 p=0.55 | 0.584 |
| | V2 | **+0.089 p=0.91 (S1 WORSE)** | +0.089 p=0.90 | 0.725 |

## The two real findings inside the failure

1. **Industry growth MEAN-REVERTS: persistence loses to climatology.** S1
   (which is 75% climatology) beat pure trailing-3y persistence in ALL 8
   growth reads (7 of 8 at p ≤ 0.05, one-sided) — i.e., extrapolating an
   industry's recent growth is measurably the WRONG prior at both 1y and
   3y. But the 25% persistence tilt added NOTHING over pure climatology
   out of sample (all vs-N1 reads within noise of zero, several slightly
   worse). The information ordering is: climatology > shrunk persistence >
   persistence. **Trailing industry growth carries no incremental
   out-of-sample information about future industry growth beyond the
   industry's own long-run distribution, on this panel, at these
   horizons.**
2. **Margin trajectory is unforecastable with own-history features.** The
   h=1 train selection itself chose κ=0 ("predict no change" — consistent
   with the measured margin-stickiness panel). The h=3 mean-reversion term
   that helped in train (−0.12 CRPS, p≈0.05) FLIPPED in verify (V2 +0.089
   worse). Direction hit rates 0.16–0.28 against the ±0.5pp band: realized
   industry margin changes exceed the flat band far more often than any
   own-history feature anticipates.

Also validated in passing: the **calibration machinery** — train-frozen
residual bands hit 0.80 coverage on their own partition exactly, and
verify coverage lands 0.67–0.79 for growth objects (mostly inside the
[0.70, 0.90] acceptance band; DM_h1 V1 at 0.623 is the one clear breach).

## Descriptive: sector-level cohort quantiles (not a gate)

On the same verify MED cells, the sector-level `base_rate_cohorts`
quantiles score CRPS 0.084 (h=1) / 0.060 (h=3) vs the industry-level
climatology-anchored S1 bands at 0.046 / 0.025 — industry-pool
distributions are ~2× sharper than sector-level firm cohorts, as expected.
The right null for INDUSTRY claims is the industry's own climatology, not
the sector cohort (the prereg §6 refinement, now measured).

## Consequences for the program (per the declared rules — no re-tuning)

1. **The official 1–3y industry trajectory prior = climatology**: the
   expanding distribution of the industry's own matched-set pool growth
   (and, for margins, "no change" with climatology bands). This is the
   number downstream engines should consume where they currently use
   static maps, and it is now the MEASURED null that any richer claim must
   beat.
2. **The industry_outlook claim ledger inherits a hard, honest null.** The
   LLM's quarterly `demand_growth_3y`/`margin_direction` claims will be
   scored against climatology and persistence controls (machinery built
   this session: `app/research/industry_outlook_ledger.py`). Given that
   even shrunk persistence could not beat climatology, an LLM claim that
   does would be a genuine finding.
3. **P1 (the priced-in gap layer) is BLOCKED at its declared
   precondition.** P1 required a VALIDATED S1 trajectory; without one, the
   gap reference degenerates to climatology, and gap-vs-own-history is the
   value factor — already adjudicated null after controls
   (`implied-bar-ic-results.md`). P1 waits for an S1-v2 with genuinely
   EXOGENOUS features (candidates: theme-diffusion states, credit impulse,
   demand-indicator leads — noting the measured null chain on
   demand→return gates). S1-v2 is a NEW prereg; this one is closed.
4. **What S1-v1 does NOT adjudicate** (scope honesty): richer feature
   sets, sub-annual data, firm-level (vs industry-level) trajectory
   prediction, and the LLM claims themselves — those live or die in the
   ledger, not here.

## Process disclosures

- **Determinism incident:** the first run of the harness derived bootstrap
  seed keys via Python's per-process-randomized `hash()`; two bootstrap
  realizations were observed before the fix (`_seed_key` enumeration).
  The paired diffs are data-deterministic; max p-value drift between the
  two realizations was 0.018 and **no gate decision differed** (0/6 in
  both). The committed harness is byte-reproducible across processes
  (verified: two full runs, identical JSON).
- The cohort-descriptive parser was repaired after the first run
  (`quantiles_json` is python-repr with `p5`-style keys); gates were
  diffed before/after and are identical.
- FY-completeness guard (§ code `FY_COMPLETENESS=0.60`): no outcome year
  was dropped — FY2025 filings were sufficiently complete in the panel.
- Outcome matched-set drop rates and the static-sector-label caveat stand
  as declared; industry qualification excluded 81 of 152 industries
  (mostly n<20 or dominant-firm), reported per the prereg.

## Artifacts

`artifacts/sector-trajectory-v1-final.json` (full per-object statistics,
selected parameters, industry halves, meta). Panel extraction:
`s1_panel.json.gz` in the session scratchpad (read-only SELECTs; the
extraction script is reproduced in the session record). Harness + tests
committed alongside this doc.
