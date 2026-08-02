# Result: N3 — the long-only exclusion book. Mechanism CONFIRMED, bar MISSED. **KILL.**

*2026-08-02 · resolves `prereg-exclusion-book-v1.md`*

**VERDICT: KILL, per the pre-registered criterion.** The long-only exclusion route is closed, the
equity leg is declared exhausted for research purposes, and effort moves to Phase 4. `qv_active:v1`
stands unchanged; nothing is adopted and nothing new is forward-registered.

---

## The measurement — 259 months, 2005-01 … 2026-07

| arm | active return | tracking error | **IR** | max DD | t | turnover | active share | positions |
|---|---|---|---|---|---|---|---|---|
| **A** — top tercile *(production)* | +1.78% | 2.87% | 0.620 | −8.3% | 2.88 | 0.093 | 0.668 | 1,058 |
| **E1** — exclude D0 *(PRIMARY)* | +1.15% | **1.47%** | **0.784** | **−5.7%** | **3.64** | **0.045** | 0.102 | 2,861 |
| **E2** — exclude D0+D1 | +1.46% | 1.95% | 0.751 | −7.4% | 3.49 | 0.053 | 0.202 | 2,543 |

| gate | required | measured | |
|---|---|---|---|
| 1 — bootstrap `P(IR_E1 > IR_A)` | ≥ 0.90 | **0.824** | ✗ |
| 2 — max drawdown | ≤ A's | −5.7% vs −8.3% | ✓ |
| 3 — deflated Sharpe (n_trials=6) | ≥ 0.95 | 0.997 | ✓ |
| 4 — **MECHANISM**: turnover | ≤ 0.75× A | 0.048× → **0.48×** | ✓ |

## The hypothesis was right, and said so in advance

§2 of the registration predicted — before the code existed — that the exclusion book would earn
**roughly half** A's gross alpha and win, if at all, on IR through lower tracking error, lower
turnover and higher capacity. It also stated that a *higher* return would be evidence the claimed
mechanism was **not** operating.

Measured: E1 earns **0.65×** A's active return (predicted ratio 0.52), with **51%** of the tracking
error, **48%** of the turnover, a better drawdown, and a higher IR and t-stat. Every directional
prediction holds, and the mechanism gate — the one gate that tests the *story* rather than the
outcome — passes comfortably.

**So this is not a failed hypothesis. It is a confirmed hypothesis that did not clear its
significance bar.** Those are different things and the distinction is the substance of this result.

## Why it missed: the bar was not achievable on this data

Bootstrapping the power at the observed effect size:

| history | P(IR_E1 > IR_A) |
|---|---|
| **259 months** (21.6 yrs — all that exists) | **0.842** |
| 518 months (43 yrs) | 0.912 |
| 777 months (65 yrs) | 0.954 |
| 1,036 months (86 yrs) | 0.970 |

**A 0.90 paired-bootstrap threshold on an IR difference of ~0.16 requires roughly 43 years of monthly
data.** The bar I pre-registered could not be cleared by any true effect of this size on this panel.
That is an error in the experimental design, recorded here rather than used to reopen the result.

It also reframes **arm C**, which missed the same 0.90 threshold at 0.772 with a similarly small
effect. Two independent constructions landing at 0.77 and 0.82, both with confirmed mechanisms and
better drawdowns, is what *underpowered tests of real small effects* look like — not what absence of
effect looks like.

**This does not change either verdict.** A bar set in advance and missed is missed; relitigating it
after seeing the number is precisely the failure the pre-registration exists to prevent. The lesson
is for the *next* registration: **compute achievable power before choosing a threshold.** A bar that
no true effect could clear is not conservative, it is uninformative.

## Caveats that survive regardless

* **Active share 0.102.** E1 is ~90% the benchmark. The registration flagged that such a book has an
  arithmetically flattered IR: it earns +1.15% on a ±10% active position. Real, but it is a
  low-tracking-error overlay, not a concentrated active book, and should never be described as one.
* **Derived from an already-searched panel.** The decile shape motivating N3 came from inspecting the
  full in-sample profile. `n_trials` is now 6.
* **Sub-period attribution was not run**, because the verdict did not turn on it. If this route is
  ever reopened, the registration's distrust condition — that a drawdown advantage concentrated in
  2008–09 is a distress-factor bet paying in one regime — must be checked first.

## Consequences

1. **Nothing is adopted.** `qv_active:v1` remains the sealed equity book.
2. **Nothing new is forward-registered.** The registration's KILL closes the route; opening a forward
   track for E1 would be circumventing a kill I wrote. If that is wanted it is an explicit override,
   made knowingly, not a continuation of this work.
3. **The equity leg is closed for research.** Across Phase 2 (2A/2B/2E) and N3, five constructions
   have now been measured against the production book. None cleared. The signal is real
   (rank IC 0.0376, t 7.91) and small, its content is short-side and unborrowable, and no long-only
   expression of it clears a significance bar on the history available.
4. **Effort moves to Phase 4** — the capacity-constrained event quadrant, which the strategy memo's
   own arithmetic favours and which is now the load-bearing half of the plan.
