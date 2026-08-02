# Result: SPAC trust arb — the mechanism EXISTS, survives costs, and is capacity-bound

*2026-08-02 · the last untested Phase-4 mechanism · resolves the open item in `plan-event-quadrant-v2.md`*

**This is the first lead in this programme to survive measurement.** It is not an adoption and not a
GO on capital — see §5 for what remains unestablished.

---

## 1. Why this test was different

The small-cap merger scout refuted the premise that capacity-constrained situations are
systematically underpriced: small deals earn the widest spread and break so much more that the Sharpe
ordering inverts. Merger arb's downside is a **probabilistic** deal break.

A SPAC's downside is **contractual**: cash sits in a trust and a holder redeems at trust value per
share. "Smaller ⇒ riskier" cannot transfer, because the floor is not a probability. That made this
the one Phase-4 mechanism the scout left untouched.

## 2. The data

`424B4` prospectuses, 2019–2023, through the 4A engine:

| | |
|---|---|
| filings enumerated | 3,294 |
| after the name pre-filter | 765 |
| written | **762** (3 rejected on an implausible trust value) |
| with a ticker | 759 (99.6%) |
| trust per share | 10.00–10.35, mean 10.039 |
| **LLM cost** | **$2.83** |

## 3. The measurement

Share ticker derived by stripping the `U` from the unit ticker — a **unit is a share plus a warrant
fraction and trades above trust by construction**, so the unit is the wrong instrument. 333 of 733
candidate share tickers are in the price panel; 309 have enough history to measure.

Median price over the first year after IPO, against the trust floor accreted at the 2-year Treasury
(`DGS2`, the tenor matching an 18–24 month deadline):

| | |
|---|---|
| trading **below** trust on the median day | **84.3%** (257 of 305) |
| median annualised return to redemption | +1.38% |
| median risk-free at IPO | +0.20% |
| **median excess over risk-free** | **+1.02%** |
| share with positive excess | **83.8%** |

Stable across vintages: 2020 +0.56% (n=45), 2021 +1.17% (n=223), 2022 +0.84% (n=27). Only 2023 is
negative (−1.31%, n=13).

## 4. Costs — and the structural point that decides it

**The exit is a redemption, not a sale.** You tender at trust value, so there is exactly **one** market
transaction. A one-time entry cost then amortises over an 18–24 month hold:

| assumed spread | half-spread | annualised | net edge |
|---|---|---|---|
| 1 tick (0.10% on $10) | 0.050% | 0.033%/yr | **+0.99%/yr** |
| 2 ticks | 0.100% | 0.067%/yr | **+0.95%/yr** |
| 5 ticks (stressed) | 0.250% | 0.167%/yr | **+0.85%/yr** |

The edge survives every assumption, including a deliberately punitive one.

**The Corwin–Schultz spread estimator returned 0.000% and was discarded.** It degenerates here for an
informative reason: SPAC shares are pinned near trust and barely move, so daily high and low are
frequently identical and a high-low estimator cannot see a spread that certainly exists. The tick
floor is used instead — one cent on a $10 share.

**What actually binds is capacity, not cost:**

| aggressiveness | book size |
|---|---|
| 5% of median daily volume, 20 days to build | **$14M** |
| 10% | $28M |
| 20% | $56M |

Median daily dollar volume per name is **$46,257** (p25 $20,436). At $20M and 1.02%, the strategy
earns **~$204k/yr**.

## 5. What is NOT established

* **Redemption mechanics are modelled as frictionless.** Holders must tender or vote; that process has
  deadlines and paperwork this measurement ignores entirely. If it fails or slips, the floor is not
  where the model puts it.
* **45% ticker coverage.** 333 of 733 candidate share tickers are in the price panel. The `U`-stripping
  derivation may systematically miss SPACs, and if the missing ones skew toward failures, +1.02% is
  flattered. This is the single largest threat to the result.
* **No entry rule.** The median day of year one is not tradeable. A real rule needs a discount
  threshold, and the achievable discount may be worse than the median.
* **In-sample, and a narrow window.** 2019–2023 spans the SPAC boom and bust. The 2023 cohort is
  already negative at n=13.
* **The economics are small.** ~$200–550k/yr at plausible capacity, against the operational cost of
  running a 300-name redemption book.

## 6. Verdict

**The capacity-constrained quadrant EXISTS — and is exactly as capacity-constrained as the name
implies.** That is a genuine finding, and it is the opposite of the merger-arb result: there the
premise was refuted; here it is confirmed *and* bounded.

It does not rescue the strategy memo's arithmetic. That assumed four strategies at **s ≈ 2.0** would
lift s̄ from 0.35 to ~0.82. What is here is a near-deterministic ~1%/yr carry over T-bills on a
$15–55M book. The Sharpe could be high — the return is close to known at purchase — but the dollars
are small and the operational surface is real.

**Recommended next step is NOT a book.** It is to close the 45% coverage gap, because that is the one
open item that could overturn the result rather than merely refine it.
