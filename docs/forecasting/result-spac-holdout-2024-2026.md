# Result: SPAC trust arb FAILS out of window — Phase 4 closes NO-GO

*2026-08-02 · resolves `prereg-spac-holdout-2024-2026.md` · closes the event quadrant*

## 1. Verdict against the pre-registered thresholds

| | registered | measured (2024–2026) | |
|---|---|---|---|
| P1 — share trades below accreted trust | ≥ 70% | **2.5%** | **FAIL** |
| **P2 — median excess over `DGS2` (primary)** | **> +0.40%/yr** | **−0.82%/yr** | **FAIL** |
| P3 — names with positive excess | ≥ 65% | **2.5%** | **FAIL** |

n = 79, comfortably above the n=30 floor below which the test was pre-declared INCONCLUSIVE. This is
a **powered failure, not a null result**.

**Per the decision rule fixed in advance: P2 fails ⇒ Phase 4 closes NO-GO.** The 2019–2023 finding is
recorded as regime-specific. No re-cut by trust size, sponsor, exchange, or domicile.

## 2. It is a sign reversal, not a weakening

| | 2019–2023 (fitted) | 2024–2026 (held out) |
|---|---|---|
| trades **below** trust | **82.2%** | **2.5%** |
| median annualised return | +1.36% | +3.21% |
| median risk-free (`DGS2`) | +0.20% | **+3.96%** |
| **median excess** | **+1.015%** | **−0.82%** |
| vintage-reweighted excess | +0.887% | −0.814% |

The raw return nearly *tripled* — and that is precisely why the metric was pre-registered as excess
over `DGS2` rather than raw return. The trust now accretes at ~4%, so a naive read of the raw column
would have called this a success. Against the T-bills a holder could simply buy instead, the edge is
**negative**.

Shares no longer trade at a discount to the floor. They trade roughly **1.6% above** it. The strategy
as specified — buy below a contractual redemption floor — **has no entry price in this market**.

Consistent across both measurable vintages: 2024 −0.88% (n=28, 65% covered), 2025 −0.77% (n=51, 85%
covered). Coverage is markedly better than the fitted sample, so this is not a coverage artifact.

## 3. What this says about the mechanism

The pre-registration named a secondary prediction that cut against the strategy: at ~5% cash yields a
SPAC trust is a far less special place to park money, so a discount that was ever compensation for
holding dead money should compress. **It did not merely compress — it inverted.**

Two explanations remain, and this window cannot separate them:

* **M2 (regime):** the 2019–23 discount was the SPAC de-rating, a one-off repricing of a bubble.
* **Rate competition:** a trust yielding 4% is an attractive cash instrument, so buyers bid the shares
  to a premium.

They are not distinguishable here and **it does not matter for the decision** — under either, there is
no discount to harvest. Recording the ambiguity rather than resolving it by assertion, because the
temptation to write the tidier story is exactly what the pre-registration exists to prevent.

Capacity independently collapsed: median daily dollar volume $19,306 across a far smaller universe,
giving a **$1.5M** book at 5% of volume against $9.9M in the fitted sample. Even had the edge
survived, the economics would not have.

## 4. Two defects found and fixed on the way

* **Window keywords missed post-2023 phrasing.** ~6% of holdout filings were rejected as
  `no_trust_value` against 0.4% in 2019–23. The extractor was never failing — it was never shown the
  field, exactly as with the earlier ticker bug. Post-2023 prospectuses state the floor as *"pro rata
  redemption price to be approximately $10.00 per public share"*. Measured offline across all
  rejects: old keywords put a trust figure in the window for **0/15**, new for **13/15**; 16 of 17
  recovered on re-run for 6¢. The rejects skewed Cayman-domiciled, so this was dropping a **subgroup**,
  not a random sample.
* **Vintage blending.** The fitted and holdout samples share one table, so the measurement script
  gained explicit vintage bounds and an incomplete-window exclusion (144 names excluded, not
  extrapolated). Regression-checked: the 2019–23 window reproduces unchanged.

## 5. Status of the fitted result

`result-spac-trust-arb-v1.md` **stands as measured** — 366 names, +1.015% raw, +0.887%
vintage-reweighted — and is now explicitly labelled **regime-specific, refuted out of window**. It is
not evidence of a harvestable mechanism and must not be cited as one.

## 6. Phase 4 is closed

Every mechanism in the event quadrant has now been measured:

| mechanism | outcome |
|---|---|
| merger arb, small-cap tilt | **REFUTED** — Sharpe inverts with size (S250 0.239 < LARGE 0.504) |
| merger break-risk prediction | **DEAD** — structure adds nothing beyond the spread |
| LARGE-cap mechanism | **REFUTED** — break rate rises with size, not falls |
| SPAC trust arb | **REFUTED out of window** — this document |

The premise that capacity-constrained event situations are systematically underpriced is not
supported. Total spend on the quadrant's LLM extraction: **~$3.85**.

Reproduce: `python scripts/measure_spac_trust_arb.py --start-year 2024 --end-year 2026`
