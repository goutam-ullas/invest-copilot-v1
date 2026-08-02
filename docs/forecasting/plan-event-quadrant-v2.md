# Plan v2 — testing the three untested event strategies, after the scout

*2026-08-02 · supersedes Phase 4's original framing in `make-plan-to-implement-sharded-koala.md`*

The scout (`result-smallcap-merger-scout-v1.md`) refuted the premise Phase 4 was built on. This plan
tests the remaining three anyway — because they were never tested — but redesigned around what the
scout actually established.

---

## 1. What the scout changed about how these must be tested

**The original design would have passed small-cap merger arb.** It measured returns and assumed
capacity-constraint implied edge. Small-cap earns **+14.14%/yr vs large-cap's +10.43%** — on returns
alone it is the winner. It was disqualified only by a **−173% cumulative drawdown**, i.e. ruin.

Three design changes follow, and they apply to all three strategies:

1. **Gate on ruin before return.** Max drawdown and tail behaviour are primary, not reported
   afterwards. A strategy that cannot be run at any leverage is not a candidate regardless of Sharpe.
2. **Every test carries a control arm.** LARGE was in the scout purely to falsify the mechanism, and
   it did — decisively, by winning. Without it the small-cap result would have read as "no edge here"
   rather than "the edge is real and the risk explains it," which is a completely different finding.
3. **State the mechanism as something that makes OTHER predictions.** "Less competition ⇒ wider
   spread" predicted a return gradient (correct) *and* implied a Sharpe gradient (wrong). Splitting
   those two predictions is what made the result interpretable.

## 2. Order: by whether the refuted premise applies

| # | strategy | does "small ⇒ underpriced" apply? | why it is ordered here |
|---|---|---|---|
| **1** | **SPAC trust arb** | **NO** | downside is bounded by a **contractual trust value**, not by a probabilistic deal break. "Small ⇒ riskier" does not transfer, because the floor is a contract. This is the genuine test rather than a repeat of the scout. |
| 2 | Odd-lot tenders | partly | mechanically distinct (round-up provisions), but capacity-bounded in the way that just failed |
| 3 | Rights offerings | **YES** | closest to the refuted premise; lowest prior |

**Prior after the scout: lowered for #2 and #3, unchanged for #1.** SPAC trust arb is the only one
whose mechanism the scout does not touch, so it is the only one that can produce genuinely new
information about whether the quadrant exists.

## 3. Prerequisite: 4A — generalise the EDGAR crawler (~2 weeks)

None of the three has data in hand. `merger_crawl.py` is already a general, resumable form-index
crawler (quarterly `master.idx` → form filter → CIK→ticker → bounded-window extraction → PIT table →
resume log). 4A parameterises the form list, extraction schema and target table.

**Regression gate:** `merger_crawl` becomes the generalised crawler's first caller and must reproduce
the existing 5,335-deal set **exactly**. If it does not, the generalisation changed behaviour and
every downstream result is uninterpretable.

| strategy | forms | terminal mark |
|---|---|---|
| SPAC trust arb | 424B4, DEF 14A (extension votes), 8-K | trust value per share |
| Odd-lot tenders | SC TO-I, SC TO-T | offer price at expiry (needs proration terms) |
| Rights offerings | 424B, S-3, 8-K item 8.01 | subscription price + rights value |

## 4. Per-strategy protocol (identical, pre-registered each time)

1. **Register before measuring** — arms, control, primary metric, decision rule.
2. **Compute achievable power first.** If no bar is calibratable (as in the scout), say so and
   register as an exploratory scout with a build decision rather than inventing a threshold.
3. **Arms:** the strategy, plus a control chosen to *falsify* its mechanism, plus a size or
   characteristic split if the mechanism predicts a gradient.
4. **Gates:** ruin first (max drawdown vs a stated ceiling), then risk-adjusted return, then
   multiplicity (deflated Sharpe at the running `n_trials`).
5. **A GO is a GO on research, never on capital.**

## 5. The cheaper parallel lead — and why it may outrank all three

**Small-cap merger arb + a break-risk model.** The scout established that small deals earn the widest
spread in the dataset *and* break far more often. Every arm used the same naive rule — hold anything
above a minimum spread — with **nothing modelling financing certainty, acquirer credit, regulatory
exposure, or hostile-vs-friendly**. The filings carrying all of that are already crawled, and the LLM
extraction pipeline for filing text already exists.

If break risk is even partially predictable, the harvestable object is *small-cap spread minus
predicted breaks*, and the scout's own numbers say that spread is the largest available.

**It needs no crawler**, so it can run against data in hand while 4A is built — or instead of it.
Given the scout lowered the prior on #2 and #3 and left #1 as the only untouched mechanism, the
strongest sequence is arguably: **break-risk model → SPAC trust arb → reassess**, treating odd-lot
tenders and rights offerings as contingent on whether either produces a live result.

## 6. Kill condition for the programme, declared now

If **SPAC trust arb** and the **break-risk model** both fail, the capacity-constrained quadrant should
be considered closed for this program — three independent tests of the premise (small-cap merger arb,
plus those two) having failed is sufficient evidence that the strategy memo's `s ≈ 2.0` assumption
does not describe strategies reachable from this data. At that point the honest move is to stop
looking for alpha in this direction rather than test #2 and #3 for completeness.
