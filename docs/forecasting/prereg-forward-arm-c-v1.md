# Forward pre-registration — arm C: calibrated alpha, proportional weights, no optimiser

*2026-08-02 · REGISTERED AT THE START OF THE CLOCK · follows `result-score-calibration-v1.md`*

**Nothing in the live book changes on the strength of this document.** `qv_active:v1` remains the
sealed equity book. This opens a **separate** forward track (`qv_calib_active:v1` / `qv_calib_lo`) so
a question that cannot be settled on the existing panel gets settled by evidence the search cannot
contaminate.

---

## 1. What is being registered, and why it cannot be answered with another backtest

Arm C — walk-forward calibrated `Ê[r]` as the alpha, weights **proportional** to it, long-only, no
mean-variance step — produced the best point estimates of the entire Phase-2 construction programme:

| | production (`qv_active:v1`) | arm C | |
|---|---|---|---|
| Sharpe | 0.606 | **0.723** | +19% |
| ann. active return | +1.75% | **+2.13%** | +0.38%/yr |
| ann. vol | 2.88% | 2.94% | ~unchanged |
| max drawdown | −8.3% | **−7.4%** | better |
| t | 2.80 | **3.34** | |
| deflated Sharpe (n_trials=4) | — | **0.997** | survives multiplicity |

**And it missed its bar.** The pre-registered gate required a paired-bootstrap
`P(Sharpe_C > Sharpe_A) ≥ 0.90`; it delivered **0.772**. That threshold was fixed before the
calibrator was written, precisely so an attractive near-miss could not be argued into a win
afterwards. It was applied and it held.

**Why not simply re-test on the panel.** Three compounding reasons:

1. The decile non-monotonicity that motivates the calibration was found by **inspecting the full
   in-sample profile**. Walk-forward fitting reduces that contamination; it cannot remove the fact
   that the decision to build a calibrator was made after seeing the answer.
2. The panel has now been searched four times over (arms A–D), and `n_trials` only ever ratchets up.
3. Re-running with any changed specification — different bin count, different shrinkage, different
   floor — is exactly the search this apparatus exists to price. **The calibrator is frozen as built.**

So the only clean arbitration is forward, and the clock starts now.

## 2. What is frozen

Frozen at registration, and **not** to be tuned while the track accrues:

| parameter | value | source |
|---|---|---|
| bins | 10, within-sector | `CALIB_N_BINS` |
| minimum prior anchors | 36 | `CALIB_MIN_PRIOR_ANCHORS` |
| shrinkage | `n/(n+24)` toward the pooled mean | `CALIB_SHRINK_K` |
| alpha | `Ê[r]` from bins, PIT (`anchor < a`) | `score_calibration.fit_walk_forward` |
| construction | proportional to positive `Ê[r]`, then the production name/sector caps | `book_construction._project_lo` |
| book | long-only, **benchmark-relative** vs the sector-matched universe | `QV_CALIB_BENCHMARK` |
| cadence | monthly seal, write-once | `forward_ledger._persist_book` |

**One disclosed difference between what was measured and what is sealed.** Arm C as backtested used
**uncapped** proportional weights; the sealed book projects them onto the production name/sector caps
so the two tracks differ only in alpha and weighting rule. Verified at the registration anchor: the
caps **do not bind** — L1 distance between capped and uncapped books is exactly **0** across 2,492
positions (max name weight 0.00068 against a 0.05 cap; max sector 0.180 against 0.25). Because bins
are assigned *within* sector, sector weight tracks sector *size*, so binding would require a large
shift in universe composition. `persist_calibrated_active_book` recomputes this L1 on every seal and
returns `caps_bind` / `caps_l1_vs_uncapped`; if it ever becomes true the forward track has silently
diverged from the measured construction and that must be disclosed before the track is read.

The forward book **refuses to seal** if the calibration is unavailable, rather than falling back to
the raw score. A fallback was correct in the backtest (early anchors have no history); in a sealed
forward track it would put a year of evidence about arm A's construction into the ledger under arm
C's name, and the label would be a lie no later check could detect.

## 3. The pre-declared decision rule

**Primary:** cumulative **active** return of `qv_calib_active:v1` minus that of `qv_active:v1`, over
matured (365-day settled) anchors, both measured against the same sector-matched benchmark.

**Earliest evaluation: 2028-08 (24 matured anchors).** Not before, whatever the interim numbers look
like. A 12-anchor read on a ~0.4%/yr expected difference is noise, and reading it early is the
failure mode this registration is designed to prevent.

**ADOPT** — replaces `qv_active:v1` as the sealed equity book — requires **all** of:
1. cumulative active-return difference **> 0** over ≥ 24 matured anchors;
2. paired bootstrap `P(Sharpe_C > Sharpe_A) ≥ 0.90` on the **forward** series alone;
3. max drawdown no worse than `qv_active:v1`'s over the same window.

**KILL** — the track is closed and the calibrator shelved — on either of:
* cumulative active-return difference **< 0** at 36 matured anchors; or
* the calibrated map's shape correlation between consecutive 12-month windows falling **below 0**
  (the calibrator would be tracking noise, not a mapping).

**Otherwise: CONTINUE.** No adoption, no kill, keep accruing. An indefinite continue is an acceptable
outcome and is not a reason to loosen the rule.

## 4. What would make me distrust an ADOPT

Recorded now so it cannot be reasoned away later:

* **A difference driven by fewer than ~5 anchors.** The measured edge is ~0.4%/yr; anything that
  arrives in a burst is a regime, not a construction effect.
* **Divergence between the two books' factor loadings.** If arm C is winning by drifting to a
  different size/value exposure, that is a factor bet, not better construction. FF5+MOM will be run
  on both at evaluation.
* **A calibration map that has materially re-shaped** since registration. The map is refitted monthly
  by design, but if the D0 cliff or the D7 peak disappears, the thing being tested has changed.
* **Any interim change to the frozen parameters in §2.** If one is changed, this registration is void
  and the clock restarts.

## 5. Verification

Guards required and in place (`tests/test_score_calibration.py`, all sabotage-tested):
* the calibrator cannot see its own anchor — PIT enforced in both Python and SQL;
* the minimum prior-anchor floor is enforced;
* the forward seal **refuses** rather than falling back;
* history persistence is idempotent — a re-run must update, not duplicate (asserted on **row count**,
  since a dict-shaped assertion passes with the unique index deleted).
