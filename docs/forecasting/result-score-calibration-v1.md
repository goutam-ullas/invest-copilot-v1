# Result: 2E — score calibration does not rescue the construction lever. **KILL.**

*2026-08-02 · resolves `prereg-score-calibration-v1.md`*

> **This is the 2E detail record.** The consolidated account of the whole construction-lever
> investigation (2A → 2B → 2E), including the mechanism and the consequences, is
> **`result-construction-lever-v1.md`** — read that first.

**VERDICT: KILL, per the pre-registered criterion.** MVO stays out of production, `qv_active:v1`
stands unchanged. The construction lever is declared dead.

> **AMENDMENT 2026-08-20 — the KILL stands for the PRIMARY; arm C is relabelled
> `UNRESOLVED — UNDERPOWERED`. The measurements below are unchanged.**
>
> The two halves of this result have different evidential standing and were being read as one.
>
> **The MVO kill is sound and is NOT a power problem.** Arms B and D lost on *drawdown*
> (−23.2% and −22.5% against A's −8.3%), a large effect measured directly, not a threshold
> near-miss. MVO stays dead. `result-construction-lever-v1.md`'s conclusion — *the optimiser is the
> problem, not the alpha*, four measurements agreeing — is unaffected.
>
> **Arm C's near-miss is a power problem.** Computed for the first time with
> `app/evals/design_power.py`: at C's observed fraction 0.772 over 259 months, **P(clearing the
> 0.90 bar) = 0.296**, and 80% power would need **2,101 months (175 years)**. Arm C beat production
> on Sharpe (0.723 vs 0.606), drawdown (−7.4% vs −8.3%) and t (3.34 vs 2.80) with DSR 0.997, and
> was tested at **30% power**. That miss carries essentially no information about whether the
> calibration works.
>
> This does not change the decision: MVO was the primary and it failed on its merits, so nothing is
> adopted. It changes what arm C may be cited as — not "calibration was refuted" but "calibration
> was not measurable on this panel". The already-registered forward track
> (`prereg-forward-arm-c-v1.md`, `qv_calib_active:v1`, earliest evaluation 2028-08) is the correct
> instrument and its existence is consistent with this reading. See
> `result-review-actions-execution-2026-08-19.md` §3.

---

## The measurement

Long-only **ACTIVE** return vs the sector-matched benchmark, 256 months (2005-01 … 2026-07). The
calibrator fell back to the raw score for its first 36 anchors (the pre-declared floor) and was live
for the remaining 220.

| arm | alpha → construction | Sharpe | ann ret | vol | max DD | t |
|---|---|---|---|---|---|---|
| **A** | raw z → within-sector tercile *(production)* | 0.606 | +1.75% | 2.88% | −8.3% | 2.80 |
| B | raw z → MVO θ=1 | 0.497 | +3.09% | 6.22% | −23.2% | 2.29 |
| **C** | calibrated Ê[r] → proportional | **0.723** | +2.13% | 2.94% | **−7.4%** | **3.34** |
| D | calibrated Ê[r] → MVO θ=1 *(PRIMARY)* | 0.531 | +2.73% | 5.15% | −22.5% | 2.45 |

The identical pre-declared bar, applied to every arm rather than only the primary:

| arm | gate 1: P(beats A) ≥ 0.90 | gate 2: maxDD ≤ 1.5× A | gate 3: DSR ≥ 0.95 | |
|---|---|---|---|---|
| B | 0.293 ✗ | −0.232 vs −0.124 ✗ | 0.959 ✓ | MISS |
| **C** | **0.772 ✗** | −0.074 vs −0.124 ✓ | 0.997 ✓ | **MISS** |
| **D** | 0.344 ✗ | −0.225 vs −0.124 ✗ | 0.966 ✓ | **MISS** |

**No arm clears the bar. The primary (D) misses two of three gates.**

## Arm C, and why it is not the result

C has the best point estimates produced by any work in this phase: Sharpe 0.723 against the
production book's 0.606, a *better* drawdown (−7.4% vs −8.3%), t = 3.34, and a deflated-Sharpe
probability of 0.997 — it comfortably survives the multiplicity correction for having tried four
specifications.

**It still misses.** The paired bootstrap gives 0.772 confidence that it genuinely beats the
baseline, against a pre-declared 0.90. That threshold was fixed before the calibrator was written,
precisely so that an attractive near-miss could not be talked into being a win afterwards. A
near-miss is a miss.

**C is recorded as a lead requiring FORWARD validation, not an adoption.** Nothing in the live book
changes on the strength of it. Note also that C's advantage is only ~0.4%/yr of extra active return
at essentially unchanged volatility — a real-looking effect, but not one that 256 months of an
already-searched panel can settle.

## What the pattern says, which is more useful than the verdict

**The optimiser is the problem, not the alpha.** Both MVO arms fail on drawdown regardless of which
alpha they are fed (B: −23.2%, D: −22.5%, against the baseline's −8.3%), while the non-optimiser arm
improves on *every* dimension. Calibration helps directionally; MVO hurts consistently. Across 2B and
2E that is now four independent measurements pointing the same way.

**Why calibration cannot do much for a long-only book.** The fitted map is:

| bin | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|---|
| Ê[r]/mo | **−2.58%** | +0.10% | +0.39% | +0.25% | +0.10% | +0.41% | +0.38% | **+0.45%** | +0.33% | +0.21% |

The positive side is nearly **flat** (+0.10% to +0.45%). Essentially all exploitable content is
"avoid bin 0" — and a long-only tercile book **already does that by construction**, since it never
buys the bottom third. There is little left for a calibrator to add.

**So the signal's real content is a short-side effect, and the short side is unborrowable.** That is
consistent with the L/S book dying at t = 0.09 once shortability and borrow were priced. No amount of
construction sophistication recovers something that is not there.

## Shape stability — flagged in advance, checked, benign

The registration named "a calibrator whose fitted shape changes sign across the window" as a reason
to distrust a PASS. Measured: correlation between first- and second-half fitted shapes **0.925**,
with **2 sign flips** — bins 2 and 3, moving between −0.0005 and +0.0012. Those are exactly the bins
the decile profile showed as statistically indistinguishable from zero; a sign flip around zero is
expected. Every load-bearing bin (0, and 5–9) holds both sign and magnitude. The flips do not
undermine the calibration.

## Secondary: the L/S book (cannot carry the decision)

| arm | A | B | C | D |
|---|---|---|---|---|
| Sharpe | 0.145 | 0.118 | 0.433 | 0.004 |
| max DD | −19.6% | −31.6% | −20.1% | −21.9% |

Same shape — C best, both MVO arms worse. Reported for consistency only: this book is a null
(t = +0.79), and the registration explicitly bars it from carrying the decision.

## Consequences

1. **MVO is not adopted.** `app/evals/mvo.py` stays out of the production path. It remains available
   for risk reporting and as the second half of any future pipeline.
2. **The risk model stands on its own merits** — first covariance estimate in the stack, giving factor
   exposures, marginal risk and tail attribution that nothing else provided.
3. **2C/2D proceed, but 2C's MOTIVATION is restated.** It was scheduled to give the allocator a fast
   clock; there is now no new allocator to feed. The honest reason to build it is that every forward
   result here is gated on a 365-day settle, so daily marks turn a 1-year loop into a daily one for
   *monitoring* — which is what makes item 4 observable before 2027. See the plan's N2.
4. **Arm C is a forward-validation candidate**, needing its own pre-registration and a forward clock,
   not a backtest re-run on this panel.
5. **The next lever is signal, not construction.** Four measurements now agree that construction is
   not where the remaining Sharpe is.
