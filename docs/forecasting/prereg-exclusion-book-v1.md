# Pre-registration — N3: can the short-side alpha be harvested LONG-ONLY, as an exclusion?

*2026-08-02 · REGISTERED BEFORE THE RUN · follows `result-construction-lever-v1.md`*

**Nothing in the live book changes on the strength of this document.** `qv_active:v1` remains the
sealed equity book. This is the last open question on the equity leg; if it fails, equity research
closes and effort moves to Phase 4's event quadrant.

---

## 1. The question, and why it is not a repeat of the construction work

Phase 2 established that the QV score's harvestable content is **avoidance**, and that it sits on the
side that cannot be traded:

| D0 | D1 | D2–D4 | D5 | D6 | D7 | D8 | D9 |
|---|---|---|---|---|---|---|---|
| **−1.02%**/mo (t −4.26) | −0.16% | ~0.00% | +0.20% | +0.26% | **+0.29%** | +0.23% | +0.14% |

D0 alone is 88% of the top-minus-bottom spread. The L/S book that would express it dies at t = 0.09
once shortability and borrow are priced. So: **is there a long-only expression of "avoid D0"?**

This is a different question from 2B/2E. Those reweighted the *same* positions against a risk model
and failed. This changes *which* information is expressed — avoidance rather than selection — and at
a completely different point on the capacity/tracking-error curve.

## 2. The hypothesis is about INFORMATION RATIO, not return — and I expect lower return

Stated plainly so it cannot be restated favourably later. From the decile profile, gross alpha:

* production top-tercile (≈ D7–D9): (0.292 + 0.229 + 0.140)/3 = **0.220%/mo ≈ 2.65%/yr**
* exclude-D0, hold D1–D9 equally: 1.03/9 = **0.114%/mo ≈ 1.38%/yr**

**The exclusion book earns roughly half the gross alpha.** The claim is that it wins anyway on
IR = active return / tracking error, because it holds ~90% of the universe rather than 33%:

* much lower tracking error (it *is* nearly the benchmark, minus the worst decile);
* much lower turnover — a name is traded only when it enters or leaves D0, not when it moves within
  the top tercile;
* much higher capacity, since weight is spread across ~9× as many names.

A result that shows higher *return* would therefore be evidence something other than this mechanism
is operating, and is grounds for suspicion rather than celebration.

## 3. Pre-registered design

**Arms** — identical anchors, cells, universe, costs, benchmark (sector-matched universe), all
long-only and measured as ACTIVE return:

| arm | construction |
|---|---|
| **A** | within-sector top tercile *(production, `qv_active:v1`)* |
| **E1** | exclude D0, equal-weight D1–D9 *(PRIMARY)* |
| **E2** | exclude D0 and D1, equal-weight D2–D9 |

Decile assignment is **within-sector** and **walk-forward**: bin edges at each anchor come from that
anchor's own cross-section, which is PIT by construction (a rank needs no history). No calibrated
`Ê[r]` is used — that is arm C's frozen object and combining them would be a new specification.

**PRIMARY test:** net information ratio, E1 vs A, over 2005-01 … 2026-07.

**PASS BAR — all four:**
1. paired-bootstrap `P(IR_E1 > IR_A) ≥ 0.90` (5,000 resamples, monthly pairs);
2. max drawdown no worse than A's (**not** 1.5× — a lower-TE book that drew down as hard as the
   concentrated one would have falsified its own premise);
3. deflated Sharpe ≥ **0.95** at `n_trials = 6` (arms A–D from 2B/2E, plus E1 and E2);
4. **MECHANISM GATE — one-way turnover materially below A's (≤ 0.75×).** This is the one gate that is
   not about the outcome. The entire case for exclusion is capacity and cost; if turnover is not
   lower, the claimed mechanism is not operating and any IR gain is coming from somewhere I have not
   identified. A pass on 1–3 with a fail on 4 is a **FAIL**, and is more interesting than a clean
   fail because it means something unexplained is driving the result.

**KILL:** miss any gate ⇒ the long-only exclusion route is closed, the equity leg is declared
exhausted for research purposes, and effort moves to Phase 4. No re-specification (different
excluded-decile count, different weighting, different bin count) to clear the bar — that is the
search this apparatus exists to price.

**If it PASSES:** it is *still* not adopted. It goes to a forward track under its own registration,
exactly as arm C did, because it was derived from an already-searched panel.

## 4. What would make me distrust a PASS

* **Higher return rather than lower TE** — see §2. That would mean the mechanism is not the one
  claimed.
* **A drawdown advantage concentrated in 2008–09.** Excluding the worst decile is close to excluding
  distress risk, which is a factor bet that pays in one regime; sub-period attribution is reported
  whether or not it is flattering.
* **Turnover lower only because the book is nearly the benchmark.** If E1's active share is so small
  that it is effectively an index fund, its IR is arithmetically inflated and economically empty.
  Active share is reported alongside IR.
* **An advantage that disappears at realistic AUM.** Both arms are costed through `cost_model` at the
  same stated AUM.

## 5. Verification

Guards must be sabotage-tested, per the practice adopted in 2A/2B/2E where **7 of 15** guards
initially passed on broken code. Specifically required: a guard that fails if decile assignment can
see future data, and a guard that fails if the two arms are measured against different benchmarks.
