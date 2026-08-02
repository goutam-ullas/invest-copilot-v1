# Pre-registration — Phase 4 scout: does small-cap merger arb justify the quadrant?

*2026-08-02 · REGISTERED BEFORE THE RUN · an EXPLORATORY scout, not an admission test*

**This does not admit a pod and cannot.** Its only job is a GO/NO-GO on the remaining ~9 weeks of
Phase 4. `merger_arb:v1` remains the admitted pod unchanged.

---

## 1. Why this is a scout and not a confirmatory test

The plan calls the event quadrant the load-bearing half of the strategy — four strategies at s ≈ 2.0
taking s̄ from 0.35 to ~0.82 — and calls the small-cap re-cut "the cheapest first win" because the
data already exists: **5,335 crawled deals, 3,684 of them cash**, needing no new crawl and no
purchase.

**I attempted to set a power-calibrated bar first, as the N3 lesson requires, and the calculation was
invalid.** Simulating the small-cap series as *baseline + a constant monthly uplift* makes the
alternative dominate the baseline in every bootstrap resample by construction, so it returned
`P = 1.000` at every effect size from 0.1%/mo upward. It measured nothing.

A valid calculation needs the small-cap series' own volatility, which is unknowable before measuring:
a smaller book holds fewer simultaneous deals, so it will be *noisier*, and that noise is a real cost
offsetting the higher spread. **The honest conclusion is that a confirmatory significance bar is the
wrong instrument at this stage**, and imposing one would be fake rigor — a number that looks like a
gate but was chosen arbitrarily.

So this is registered as what it is: a scout, with a **decision rule about what to build next**, not
a claim about statistical significance.

## 2. What is being measured

Deal size = target **market cap at announce**, PIT, from `sharadar_sf1` (`dimension='ARQ'`,
`datekey <= announce_date`), in **raw dollars** — the first version of this query used
millions-scaled thresholds and put 3,613 of 3,684 deals in the ">$10B" bucket, which is how the units
error was caught. Verified against known values (AAPL $4.11T, KO $339B).

| bucket | deals |
|---|---|
| < $250M | **1,624** |
| $250–500M | 497 |
| $500M–2B | 844 |
| $2–10B | 554 |
| > $10B | 94 |
| unknown | 71 |

**Baseline (the incumbent, full sample):** 310 months, +12.46%/yr, vol 30.88%, **Sharpe 0.404**.

**Arms** — the existing `merger_pod` machinery, unchanged except for a size filter on the deal set, so
every cost, spread cap, pendency cap and resolution rule is identical:

| arm | deal universe |
|---|---|
| **FULL** | all cash deals *(the incumbent)* |
| **S250** | target market cap < $250M |
| **S500** | target market cap < $500M |
| **LARGE** | target market cap ≥ $2B *(the control — see §4)* |

## 3. The pre-declared decision rule

**GO — Phase 4 proceeds to 4A (generalise the EDGAR crawler) and the remaining strategies —**
requires all three:

1. **A size gradient exists in the predicted direction**: `Sharpe(S500) > Sharpe(FULL) >
   Sharpe(LARGE)`. This is the mechanism claim. A gradient is far more informative than any single
   bucket beating the baseline, because the thesis is specifically that *less institutional capital
   competes for small deals*.
2. **`Sharpe(S250) ≥ 0.65`** — a floor, not a significance test. Below that, even a real effect is
   not worth nine weeks against the alternatives.
3. **The small-cap book is investable**: median ≥ 8 simultaneously-active deals, so it is a book
   rather than a handful of concentrated bets.

**NO-GO — the quadrant thesis is not supported by the one dataset already in hand, and Phase 4 is
reconsidered before any further build** — on either:
* no size gradient (S500 ≤ FULL, or LARGE ≥ FULL); or
* `Sharpe(S250) < 0.50`.

**Anything else: INCONCLUSIVE**, which means the scout did not settle it and the decision must be
made on other grounds — explicitly *not* a licence to re-cut at new thresholds until something passes.

## 4. Controls and honesty conditions

* **LARGE is the placebo.** If large-cap deals score as well as small-cap, the story is not
  "institutional capital competes away the small-deal spread" and any small-cap edge is something
  else — most likely survivorship or a data artifact.
* **Search size declared now:** four arms, three size thresholds. If this scout returns GO, any
  subsequent registration on this data carries `n_trials ≥ 4` from here.
* **Crisis fragility is already known and is not re-litigated by this scout.** `merger_arb` has a GFC
  record of Sharpe −1.09 and maxDD −57%; smaller deals are *more* likely to break in a crisis, not
  less. A GO here is a GO on further research, never on capital.
* **What would make me distrust a GO:** an edge concentrated in pre-2010 (when small-deal spreads
  were structurally wider and electronic arb was thinner); or a result driven by deals whose outcome
  is `unknown`/unresolved rather than by completed ones.

## 5. Verification

The size filter must not change anything else about the book. A guard asserts that FULL, reproduced
through the filtered code path with no size restriction, returns the **identical** series to
`merger_pod.net_return_series()` — so any difference between arms is the size cut and nothing else.
