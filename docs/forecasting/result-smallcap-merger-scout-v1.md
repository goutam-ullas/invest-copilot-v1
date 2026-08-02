# Result: Phase-4 scout — small-cap merger arb. **NO-GO.** The gradient runs backwards.

*2026-08-02 · resolves `prereg-smallcap-merger-scout-v1.md`*

**VERDICT: NO-GO, per the pre-registered rule.** The quadrant thesis is not supported by the one
dataset already in hand. `merger_arb:v1` stands unchanged; nothing is adopted, nothing is de-admitted.

---

## The measurement — 310 months, 3,381 cash deals, incumbent machinery

Size = target market cap at announce, PIT (`sharadar_sf1` ARQ, `datekey <= announce_date`, raw USD).
Every arm runs `merger_pod`'s own spread caps, pendency cap, cost model and resolution rule; only the
deal set differs.

| arm | deals | ann return | vol | **Sharpe** | max DD | t |
|---|---|---|---|---|---|---|
| **FULL** *(incumbent)* | 3,381 | +12.46% | 30.9% | 0.404 | −73.8% | 2.05 |
| **S250** (< $250M) | 1,487 | **+14.14%** | **59.1%** | **0.239** | **−173%** | 1.21 |
| **S500** (< $500M) | 1,952 | +15.89% | 55.4% | 0.287 | −110% | 1.46 |
| **LARGE** (≥ $2B) *(placebo)* | 578 | +10.43% | **20.7%** | **0.504** | −42.6% | 2.46 |

| gate | required | measured | |
|---|---|---|---|
| 1 — size gradient S500 > FULL > LARGE | yes | **inverted** | ✗ |
| 2 — Sharpe(S250) ≥ 0.65 | ≥ 0.65 | **0.239** | ✗ |
| guard — FULL reproduces the incumbent exactly | must | **yes** | ✓ |

NO-GO triggers on either `S500 ≤ FULL` or `Sharpe(S250) < 0.50`. Both fired.

## The mechanism is CONFIRMED on returns and REFUTED on risk

The thesis was that less institutional capital competes for small deals, so their spreads are wider.
**That half is right:** S250 earns +14.14%/yr and S500 +15.89%, against +12.46% full-sample and
+10.43% large-cap. The return gradient runs exactly as predicted.

**The risk more than consumes it.** Volatility nearly triples from 20.7% (LARGE) to 59.1% (S250), so
the Sharpe ordering inverts completely: **LARGE 0.504 > FULL 0.404 > S500 0.287 > S250 0.239**.

Small deals are not mispriced. They are *riskier*, and the wider spread is compensation for a break
risk that shows up as ruin: S250's −173% cumulative drawdown on a notional-1 series is not a bad
stretch, it is wipe-out. A strategy cannot be run there at any leverage.

**The placebo did its job.** LARGE was in the design specifically to falsify "institutional capital
competes away the small-deal spread". It came out the **best of all four arms**. Had it merely
matched, the result would have been ambiguous; coming first refutes the mechanism directly.

## What this does and does not establish

**Established:** the capacity-constrained premise — that being too small for institutional capital is
itself an edge — is false for merger arb on 26 years of data. The most capacity-constrained cut is
the worst risk-adjusted book, not the best.

**Also established:** the incumbent `merger_arb` pod runs at Sharpe **0.404**, nowhere near the
**s ≈ 2.0** the plan's arithmetic assumed for event strategies. That arithmetic — "four strategies at
s ≈ 2.0 take s̄ from 0.35 to ~0.82" — rested on an assumed number that the one measurable member of
the family does not come close to.

**NOT established:** that odd-lot tenders, rights offerings and SPAC trust arb behave the same way.
They were not tested and this scout says nothing directly about them. But they share the premise this
scout refuted — that small, awkward, capacity-constrained situations are systematically
underpriced — so the prior on them should fall, not stay put.

**CORRECTED 2026-08-02 — LARGE is a legitimate candidate, and my first reading of it was wrong.**
I originally recorded LARGE as "an attractive result found by a size search … not the registered
question", and declined to act on it. That was mistaken on the facts: **LARGE was a PRE-REGISTERED
arm** (§2 of the registration, the placebo), so `n_trials = 4` prices it exactly and no search
occurred. Measured properly on the 286 months the two series share:

| | LARGE | FULL (same window) |
|---|---|---|
| Sharpe | **0.504** | 0.291 |
| deflated Sharpe, n_trials=4 | **0.961** (passes at 95%) | — |
| paired bootstrap P(LARGE > FULL) | **0.845** | — |
| kurtosis | 11.6 | — |

Note FULL scores **0.291** on the common window, not the headline 0.404 — LARGE's series begins
later — so the like-for-like gap is *wider* than the scout table implied.

By the corrected principle (*price the search, do not forbid discovery*), LARGE clears two of three
admissibility tests: it survives multiplicity at the true arm count, and its mechanism is statable
independently and makes further predictions — large deals carry committed financing and sophisticated
counterparties, so the edge should be **reliability rather than spread**, and indeed LARGE earns the
*lowest* return of any arm while posting the best Sharpe. What it lacks is confirmation on data not
used in the discovery. **That is what a forward track is for**, and it is the same position arm C and
E1 occupy.

Its bootstrap of 0.845 sits in the same 0.77–0.85 band as arm C (0.772) and E1 (0.824). Three
independent findings with confirmed mechanisms clustering there is what the N3 power analysis
predicted — a 0.90 paired-bootstrap threshold on effects of this size needs decades of monthly data.
An instrument limitation, not three nulls.

**Caveat that stands:** kurtosis 11.6. Merger arb is short optionality by construction; LARGE's
−42.6% drawdown is the mild version of that, not its absence.

## What it cost, and why that matters

Three hours and no new data. The plan budgeted **~10 weeks** for the quadrant: 2 to generalise the
EDGAR crawler, 8 for four strategies. The cheapest possible test — a size filter on deals already
crawled — was enough to invert the thesis's central mechanism before any of that was spent.

## Consequences

1. **Phase 4 is not started as written.** The premise it rests on is refuted for the one member of
   the family that could be tested with data in hand.
2. **`merger_arb:v1` is unchanged** — still admitted, still crisis-fragile (GFC Sharpe −1.09,
   maxDD −57%), still a decorrelated stream rather than drawdown insurance.
3. **The open question is no longer "which event strategy"** but whether the capacity-constrained
   quadrant exists at all in the form the strategy memo assumed. That deserves an answer before nine
   more weeks are committed to it.
