# Pre-registration draft — is the QV blend miscalibrated on a repaired value factor?

*2026-07-31 · DRAFT, not yet committed as a registration · companion to `restatement-v2-2026-07-31.md`*

**Status: nothing changes in the live book on the strength of this document.** `qv_factor` remains the
sealed equity signal (`qv_active:v1` / `qv_active_lo`). This scopes the work required *before* any
change would be legitimate, and states in advance what result would justify one.

---

## 1. What prompted this, and why it is not "value won"

F12 rebuilt the value factor's denominators from the anchor-date market cap instead of SF1's
report-date snapshot. Re-running the nine-specification landscape afterwards:

| spec | Sharpe before | Sharpe after | alpha before | alpha after | has a PRICE denominator? |
|---|---|---|---|---|---|
| **value** | 0.478 | **0.769** | 1.54% | **2.28%** | **yes — F12 targets it** |
| quality | 0.418 | 0.416 | 0.90% | 0.89% | no |
| momentum | 0.308 | 0.307 | 1.75% | 1.75% | no (price-only, no fundamental) |
| lowvol | 0.262 | 0.266 | 2.89% | 2.89% | no |
| qv (50/50) | 0.729 | 0.703 | 1.51% | 1.55% | half |

**This is a natural experiment with three built-in placebos.** Quality, momentum and lowvol have no
price-bearing denominator, so F12 should not touch them — and it doesn't (0.418→0.416, 0.308→0.307,
0.262→0.266). Only the factor the fix targeted moved, and it moved a lot. That is mechanistic
evidence, not a lucky draw, and it means **Phase 0 (establish the mechanism) is already done.**

**The right question is therefore not "is value better than qv".** It is:

> The 50/50 quality/value blend was calibrated when the value input was contaminated with roughly a
> quarter of price reversal. Now that the input is repaired, is 50/50 still the right weight?

That framing matters because it changes what would count as evidence. "Value now scores higher" is a
post-hoc observation on the sample I searched. "The blend was fitted on a broken input" is a
*mechanistic* reason to re-derive a parameter — which is a legitimate thing to do, and a different
thing from picking the winner.

## 2. What is already established vs what is being tested

**Established (no further work needed):**
- F12's effect is specific to the value factor (placebo table above).
- Value's repaired standalone alpha is 2.28% at t = 3.86 on the full sample.

**NOT established, and what this work must decide:**
- Whether the optimal quality/value weight has moved, or whether 50/50 is robust.
- Whether any re-weighted blend survives being a *tenth-plus* specification.
- Whether the improvement holds outside the sample the search ran on.

## 3. The honest problem with any test on this data

I found the effect by looking. Every subsequent test on the same panel inherits that. The deflated
Sharpe partly handles it — that is exactly what `n_trials` is for — but not fully, because the
*decision to elevate value* was itself made on the outcome.

There is no clean hold-out available. International would be genuinely independent but there are no
PIT international fundamentals (documented as a five-figure purchase). So the design below uses the
weakest-contamination evidence available on this data, and defers the real arbitration forward.

## 4. Pre-registered design

**PRIMARY hypothesis (one, declared in advance).** On a weight sweep `w_value ∈ {0.4, 0.5, 0.6, 0.7,
0.8, 1.0}` with `w_quality = 1 − w_value`, the argmax-by-alpha weight differs from 0.5 **and** the
resulting blend clears deflated Sharpe at the enlarged family size.

- **Metric:** FF5+MOM alpha t-statistic on the ACTIVE (long-only vs sector-matched universe) return —
  the deployable form, not the retired L/S one.
- **Family size:** 9 existing specs + 6 sweep points = **`n_trials = 15`**, and the registration id
  becomes `book:v2`. This is the cost of asking the question, paid up front.
- **Threshold:** deflated Sharpe > 0.95 at n_trials = 15, using the realised dispersion of all 15
  trial Sharpes (not the analytic fallback — the estimator mismatch that produced a spurious 0.9382
  earlier in this workstream).

**SECONDARY, each reported with the Bonferroni-adjusted alpha:**
1. Walk-forward selection over the enlarged spec set — does it pick the re-weighted blend, and how
   often? (`qv` currently wins 201/223 months.)
2. Horizon robustness: repeat at 90d and 180d forward returns. The search used 30d.
3. Size-slice robustness: large-cap vs mid-cap sub-panels. Value premia are known to differ by size,
   so a result present in only one slice is a weaker claim, not a stronger one.

**Validity conditions — if these fail the run is not evidence, whatever it says:**
- outcome winsorization off, exit-side marks on, tradeable-universe filter applied, per-instrument
  costs on Σ|Δw| (i.e. the full post-remediation pipeline);
- placebo check re-passes: quality/momentum/lowvol must remain ~unchanged across the sweep, since the
  sweep does not touch them;
- the deflation uses realised trial dispersion.

## 5. Decision rule, stated before the result exists

**Switch the sealed signal only if ALL of:**
1. the primary clears (argmax ≠ 0.5 **and** deflated Sharpe > 0.95 at n_trials = 15);
2. walk-forward selection prefers the new weight in a clear majority of months;
3. the direction is consistent across both horizon and both size slices — not present in one cut only;
4. a **new registration id** (`book:v2`) is committed with the enlarged family, *before* any reseal.

**Otherwise: keep 50/50 and record the negative.** A result that says "50/50 is robust to repairing
value" is a genuinely useful finding and must be published with the same prominence as a switch.

**Explicitly NOT permitted:** reseal without a new registration; a finer sweep after seeing the coarse
one; changing the metric; or dropping a size slice that disagrees.

## 6. Forward arbitration — the only clean test

Regardless of the outcome above, seal `value`-weighted and 50/50 blends as **parallel forward tracks**
under `book:v2`. The forward ledger is the only arbiter that cannot be contaminated by the search.

**Honest power statement:** the two specs are highly correlated (the blend is half value), so a
forward head-to-head is a small difference between two similar series. The paired per-anchor
difference is the right form and helps considerably, but at monthly anchors and a 90d horizon this
needs **~3+ years** to say anything. That is the real timeline; the sample tests above are interim
evidence, not the verdict.

## 7. Cost

| step | effort |
|---|---|
| Weight sweep, 6 points × 1 build pass | ~2h compute, existing harness (`f8_walkforward.py` generalises) |
| Horizon + size-slice robustness | ~3h compute |
| `book:v2` registration + parallel seals | ~half a day |
| Forward arbitration | ~3 years to a verdict |

No new data purchase. No new dependency. The whole sample-side question is roughly one day.

## 8. The failure mode this design exists to prevent

That the sweep runs, some weight scores better than 0.5, the book is resealed on it, and the
"survives search" figure on the public page is quietly recomputed at `n_trials = 9` as though the
sweep never happened. Every element above — the pre-declared family of 15, the new registration id,
the decision rule, the mandated publication of a negative — exists to make that specific sequence
impossible rather than merely discouraged.
