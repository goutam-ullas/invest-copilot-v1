# Result: SPAC trust arb — the mechanism EXISTS, survives costs, and is capacity-bound

*2026-08-02 · the last untested Phase-4 mechanism · resolves the open item in `plan-event-quadrant-v2.md`*

> ## ⛔ REFUTED OUT OF WINDOW — see `result-spac-holdout-2024-2026.md`
>
> The pre-registered 2024–2026 holdout **fails all three thresholds**, and not marginally: the sign
> reverses. 82.2% of shares traded below the trust floor in 2019–23; **2.5%** do in 2024–25, where the
> median excess is **−0.82%/yr** against +1.015% here. n=79, above the inconclusive floor.
>
> **Everything below stands as measured but is regime-specific.** It is NOT evidence of a harvestable
> mechanism and must not be cited as one. Phase 4 is closed NO-GO.

**This was the first lead in this programme to survive measurement** — and it did not survive the
held-out window. It is not an adoption and not a GO on capital; see §5 for what remains unestablished.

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

*Revised 2026-08-02. The v1 numbers below were re-derived after the §5 coverage caveat was
investigated; the result HOLDS at wider coverage. See §3a for what changed and why.*

A **unit is a share plus a warrant fraction and trades above trust by construction**, so the unit is
the wrong instrument and the share ticker must be resolved. `app/evals/spac_tickers.py` does this and
**validates** each candidate against the SPAC's own IPO date. 366 of 737 distinct SPACs resolve to a
share with prices; 365 have enough history to measure.

Median price over the first year after IPO, against the trust floor accreted at the 2-year Treasury
(`DGS2`, the tenor matching an 18–24 month deadline):

| | v1 (naive strip) | **revised** |
|---|---|---|
| names measured | 305 | **365** |
| trading **below** trust on the median day | 84.3% | **82.2%** |
| median annualised return to redemption | +1.38% | +1.36% |
| median risk-free at IPO | +0.20% | +0.20% |
| **median excess over risk-free** | +1.02% | **+1.014%** |
| share with positive excess | 83.8% | **82.2%** |
| wrong-company series excluded | 0 | **39** |

By vintage — and note the **coverage gradient**, which is the real residual limitation:

| vintage | measured | true | coverage | median excess |
|---|---|---|---|---|
| 2019 | 1 | 38 | 2.6% | *(unmeasured)* |
| 2020 | 51 | 170 | 30.0% | +0.61% |
| 2021 | 266 | 437 | 60.9% | +1.17% |
| 2022 | 32 | 65 | 49.2% | +0.66% |
| 2023 | 15 | 27 | 55.6% | −1.40% |

The measured sample is **73% a 2021 cohort**. Reweighting the per-vintage medians by TRUE vintage
counts (2019 excluded, n=1) gives **+0.887%** — the headline the strategy should be judged on.

## 3a. What the coverage investigation actually found

**The 45% gap was not missing data, and a price backfill would not have fixed it.** The prices were
already in `sharadar_sep`; the *derivation* was wrong in four ways: the `.U` listing convention
(`FST.U` → `FST.`, a trailing dot matching nothing), post-merger renames (`AMHCU` → `AMPL`), Sharadar's
numeric reuse-suffixes (`VELO1`, `TRON2`), and — the dangerous one — **ticker reuse**, where the naive
strip *resolves* and silently reads a different company's prices. `ROCC`'s series begins four years
before its own SPAC listed. 39 such names are now rejected rather than measured.

**A defect introduced during the repair, and caught.** An intermediate resolver fell back to the UNIT
ticker when the share was absent. That resolved ~240 extra names and dropped "trades below trust"
from 84% to 58% — not a finding, just units being priced as shares. The fallback was removed and a
regression test added; resolving to the wrong instrument is worse than not resolving at all.

**The residual 309 are unit-only in Sharadar** and are indistinguishable from the measured names on
every observable term (trust $10.00, 24 months, $200M raised). What they are *not* indistinguishable
on is date — hence the reweighting above.

## 4. Costs — and the structural point that decides it

**The exit is a redemption, not a sale.** You tender at trust value, so there is exactly **one** market
transaction. A one-time entry cost then amortises over an 18–24 month hold:

| assumed spread | annualised cost | net edge (raw) | net edge (vintage-reweighted) |
|---|---|---|---|
| 1 tick (0.10% on $10) | 0.025%/yr | **+0.99%/yr** | **+0.86%/yr** |
| 2 ticks | 0.051%/yr | **+0.96%/yr** | **+0.84%/yr** |
| 5 ticks (stressed) | 0.126%/yr | **+0.89%/yr** | **+0.76%/yr** |

The edge survives every assumption, including a deliberately punitive one.

**The Corwin–Schultz spread estimator returned 0.000% and was discarded.** It degenerates here for an
informative reason: SPAC shares are pinned near trust and barely move, so daily high and low are
frequently identical and a high-low estimator cannot see a spread that certainly exists. The tick
floor is used instead — one cent on a $10 share.

**What actually binds is capacity, not cost:**

| aggressiveness | book size (v1) | **revised** |
|---|---|---|
| 5% of median daily volume, 20 days to build | $14M | **$9.9M** |
| 10% | $28M | $19.8M |
| 20% | $56M | $39.6M |

Median daily dollar volume per name is **$27,111**, not the $46,257 v1 reported — the naive strip's
sample was skewed toward the more liquid names, so **capacity is ~40% worse than first published**.
At $20M and the reweighted +0.89%, the strategy earns **~$177k/yr**.

## 5. What is NOT established

* **Redemption mechanics are modelled as frictionless.** Holders must tender or vote; that process has
  deadlines and paperwork this measurement ignores entirely. If it fails or slips, the floor is not
  where the model puts it.
* ~~**45% ticker coverage.**~~ **CLOSED 2026-08-02** — see §3a. It was a derivation defect, not a data
  gap; coverage is now 366/737 and the excess is unchanged at +1.01% raw. What survives is narrower:
  **the residual 309 are unit-only in Sharadar and skew to early vintages** (2019 is 2.6% covered and
  effectively unmeasured), so the honest headline is the vintage-reweighted **+0.89%**, not +1.02%.
* **The edge is concentrated in 2021.** 266 of 365 measured names are 2021 IPOs, the vintage where
  SPACs de-rated hardest. 2023 is negative (−1.40%, n=15). Whether this is a persistent discount or a
  one-regime artifact of the SPAC bust is NOT established by this window.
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

**Recommended next step is NOT a book.** ~~It is to close the 45% coverage gap~~ — that is now done
(§3a) and the mechanism survived it, at a ~13bp haircut and ~40% less capacity than first published.

The open question is no longer coverage but **regime**: 73% of the measured sample is the 2021
vintage, and 2023 is negative. Before any capital, the test that matters is whether the discount
persists **out of this window** — which means the 2024–2026 cohort, which this crawl does not
contain. That is a forward-selection question, and the programme already has the machinery to seal
one rather than argue about it.

## 7. Reproducing this

```
python scripts/measure_spac_trust_arb.py
```

The v1 numbers were produced ad-hoc and could not be re-run, which is how the derivation defect
survived publication. The measurement is now a committed script over a validated resolver
(`app/evals/spac_tickers.py`, 8 tests including sabotage checks on the collision and unit-fallback
guards).
