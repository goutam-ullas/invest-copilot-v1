# Pre-registration: SPAC trust arb, held-out 2024–2026 cohort

*Written 2026-08-02, BEFORE the 2024–2026 crawl is run. Nothing in this window has been looked at.*

## 1. What is being tested and why this is the right test

`result-spac-trust-arb-v1.md` measures 2019–2023 and finds SPAC shares trade below their contractual
trust floor on 82.2% of median days, for a vintage-reweighted **+0.887%/yr** excess over `DGS2`.

The coverage objection is closed. **The surviving objection is regime**: 266 of 365 measured names are
2021 IPOs — the vintage in which SPACs de-rated hardest — and 2023 is negative (−1.40%, n=15). Two
explanations fit the same data:

* **M1 (mechanism):** a contractual floor plus a structurally illiquid, unloved instrument produces a
  persistent discount. Then it should appear in ANY vintage.
* **M2 (regime):** the discount was the 2021–22 SPAC de-rating, a one-off repricing of a bubble.
  Then it should be absent once the bubble finished clearing.

These make **opposite predictions out of window**, which is what makes this worth running rather than
arguing. 2024–2026 was never crawled, so it is genuinely held out rather than merely unfitted.

## 2. The rate environment is a feature of this test, not a confound

2024–2025 short rates are ~4–5% against ~0.2% in 2021. This matters and is why the metric is **excess
over `DGS2`, not raw return**:

* the trust accretes far faster, so raw returns to redemption will look BETTER in 2024 for reasons
  that have nothing to do with the mechanism;
* excess normalises exactly that. A holder can buy T-bills instead; only the spread over them is edge.

A secondary prediction follows, and it cuts AGAINST the strategy: when cash yields 5%, a SPAC trust is
a much less special place to park money, so the discount *should* compress if the discount was ever
compensation for holding dead money. If excess survives at 5% rates, that is stronger evidence for M1
than the 2021 result was.

## 3. Predictions — stated before the run

| # | prediction | M1 (mechanism) | M2 (regime artifact) |
|---|---|---|---|
| P1 | share trades below accreted trust, median day of year 1 | **≥ 70%** | < 60% |
| P2 | median excess over `DGS2` | **> +0.40%/yr** | ≤ 0 |
| P3 | share of names with positive excess | **≥ 65%** | ~50% |

**Primary endpoint is P2.** P1 and P3 are supporting; a pass on P1 with a fail on P2 means the
discount exists but is smaller than the risk-free rate, which is not a strategy.

## 4. Decision rule — fixed in advance

* **All three pass** → the mechanism is not 2021-specific. Open a **sealed forward-selection track**
  for the live cohort. Still NOT a capital allocation: capacity (~$10M) is unchanged and remains the
  binding constraint.
* **P2 passes, P1 or P3 marginal** → mechanism plausible but weak; record and STOP. No track, no
  capital, no further spend.
* **P2 fails** → **Phase 4 closes NO-GO.** The 2019–23 result is recorded as regime-specific and the
  event quadrant is done. No re-cut, no subgroup search, no "but 2024 was unusual".

The last clause is the one that matters. The temptation on a P2 failure will be to slice by trust
size, sponsor, or exchange until something survives. That is exactly the multiplicity this programme
has been repeatedly burned by, and it is pre-committed against here.

## 5. Known limitations, stated now rather than after

* **Truncation.** A 2025 IPO with a 24-month deadline has not reached redemption. Redemption value is
  COMPUTED from the contractual floor, as in v1, not observed — so this measures the discount, not
  realised outcomes. Names whose first-year window is not yet complete are excluded, not extrapolated.
* **Small n is likely.** SPAC issuance collapsed after 2022. If the 2024+ cohort yields fewer than 30
  measurable names, the test is **INCONCLUSIVE, not a pass** — and inconclusive resolves as "stop",
  not as "run it again with a looser filter".
* **Coverage.** The same unit-only-in-Sharadar limitation applies. Resolution rate is reported, and
  the vintage-reweighting from v1 §3 is applied if coverage is again uneven.
* **The name pre-filter is loose** (`ACQUISITION|BLANK CHECK`). It misses SPACs named otherwise. That
  biases n downward, not the excess.

## 6. Cost

~$2 in Haiku extraction at the engine's measured $0.0037/filing. This is a cheap question with a
binary answer, which is the only reason it is being asked at all.
