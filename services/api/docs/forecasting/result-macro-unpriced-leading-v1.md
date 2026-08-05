# Result — macro-unpriced-leading-v1: 38/38 NULL. The consensus absorbs the spine's flow information within one vintage cycle.

**Run 2026-08-06** under `prereg-macro-unpriced-leading-v1.md` (declared and
committed first, commit `1f647474`). Harness:
`app/evals/macro_unpriced_leading.py` (3 tests green incl. an end-to-end
planted-driver graduation). Data: session-scratchpad SQLite mirror; seed
20260807; zero LLM/network/prod access. Full ledger:
`artifacts/macro-unpriced-leading-v1-final.json`.

## The read

| | |
|---|---|
| Family (enumerated = computed) | **38** (19 predictors × 2 subjects → next-revision outcome) |
| Events | 33 usable vintages (train 22 ≤ 2019, verify 11 ≥ 2020) |
| BH-FDR q=0.05 realized threshold | **0** — nothing cleared the step-up (best raw p = 0.004 vs the 0.0013 needed at rank 1) |
| Train survivors / graduates | **0 / 0** — verify never ran, per protocol |

**Verdict (the prereg's declared zero-graduate consequence):** at the
achievable power (train MDE ≈ 0.22–0.27 mean IC), the IMF consensus's
CROSS-COUNTRY revision allocation is efficient with respect to the macro
spine's flow information. Nothing in BIS credit/DSR/rates/inflation
changes-and-accelerations, GPR shocks, or the consensus's own past revisions
predicts which countries get revised up vs down at the next vintage. The
program ends here; this family is not re-mineable (one-shot rule).

## Two findings inside the null

1. **Cross-country revision stickiness does not exist in this panel.** The
   pre-flagged KNOWN-MECHANICS predictor (past revision → next revision, the
   Coibion–Gorodnichenko under-reaction term) reads **−0.015 (gdp) / −0.011
   (cpi), p ≈ 0.88** — dead flat. Reconciliation (post-hoc, labeled): the CG
   literature's stickiness is a TIME-SERIES property of aggregate consensus
   (revisions positively autocorrelated through time for a given economy).
   Our design deliberately tests the CROSS-SECTIONAL claim — does the
   *relative* pattern of revisions across countries repeat — and it does
   not. Under-reaction, where it exists, is a common global factor, not a
   country-allocation inefficiency. This is precisely why the banked
   `macro_revision:v1` (which trades the TIME dimension of US revisions
   against assets) works while cross-country formulations keep dying —
   mining-v1's null on per-country revision→relative-equity ICs and this
   null are two faces of the same fact.

2. **The strongest unpromotable near-miss:** `policy_rate accel → relative
   CPI revisions` **+0.157 (p=0.004)**, with `policy_rate chg` +0.120
   (p=0.007) beside it — countries whose central banks are accelerating rate
   changes tend to get relative upward inflation revisions at the next WEO.
   Economically coherent (the central bank reacts to inflation information
   the WEO hasn't absorbed). It did NOT clear the declared deflated bar and
   under the one-shot rule cannot be promoted or re-tested on this sample.
   The only legitimate path is FORWARD: a new tiny-family declaration on
   vintages that accrue from 2026-10 onward. Power honesty: detecting IC
   0.15 at one-sided 5%/80% needs ~27 fresh events ≈ **13.5 years** at 2
   vintages/year — recorded so nobody mistakes this for a near-term
   candidate. It is a note in the ledger, not a signal.

The remaining 34 tests: |mean IC| ≤ 0.16, all p ≥ 0.047 raw, uniformly
distributed — consistent with a true global null after accounting for the
two clustered policy-rate reads above.

## What this closes out (the two-program arc)

614 preregistered tests across mining-v1 and this program now bound the
"unpriced macro leading indicator" question on the current spine:

| Where unpriced information was sought | Verdict |
|---|---|
| Macro LEVELS → cross-country equity returns | Dead OOS (v1: train-era ICs → 0.00 post-2013) |
| Macro levels/flows → US cross-asset returns (monthly TS) | Unpowerable — excluded ex ante, stands |
| Macro flows → cross-country relative revisions (this run) | Null — consensus absorbs within one cycle |
| Consensus revisions → asset reaction | **The one that pays** — `macro_revision:v1`, banked (stale-placebo-verified news reaction) |
| Inflation persistence → real bond erosion | Covariate-grade graduate (v1), forward monitor declared |
| Policy-rate cycle continuation, CPI mean-reversion | Known-mechanics, quantified (state-engine context) |

The coherent picture: on this spine, public macro data's tradable content
is concentrated at the **event of consensus updating**, not ahead of it —
the market under-reacts to the update itself (the banked sleeve's placebo
proved that), while both the update's cross-country allocation and asset
prices' levels already embed everything slower. Unpriced-leading-indicator
hunting on ADDITIONAL series (auction demand, SOMA, fiscal flows, COT,
FTD) faces the same power wall unless it has either (a) an event-panel
structure like this one, or (b) a cross-sectional universe of instruments —
those are the only admissible future designs, and each needs its own
declaration.

## Determinism & artifacts

Seed 20260807, n_boot 4000, numpy-only. Ledger:
`artifacts/macro-unpriced-leading-v1-final.json`. No governed table written;
no book, allocator, or sealed track touched.
