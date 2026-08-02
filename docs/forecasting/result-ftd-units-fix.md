# Result: `ftd_pod` was half a price factor, and its tradability guard was INERT

*2026-08-03 · closes item 1 of `plan-open-debt-v1.md`*

## 1. The bug

`_intensity_at` divided FTD **shares** by **dollar** volume, defended in a comment on the grounds
that intensity is a rank signal so a monotone transform is harmless. The premise is true; the
conclusion does not follow. Since `dollar_vol = share_vol × price`:

```
intensity_computed = (FTD shares / share_vol) / price = intensity_true / price
```

Dividing by price is monotone **within** a symbol but not **across** symbols, and this signal is
ranked cross-sectionally. The module docstring specified "average daily share volume" all along —
only the implementation disagreed.

## 2. Measured, not asserted

64 rebalance months, 6,222 symbols (`scripts/measure_ftd_units_fix.py`):

| | |
|---|---|
| median Spearman(old intensity, price) | **−0.5377** |
| long-leg membership overlap (Jaccard) | 0.5823 |
| short-leg membership overlap | 0.6322 |
| ann. Sharpe, old → new | **0.105 → 0.581** |

The confound is strong and its sign matches the algebra: the old pod ranked high-priced names into
the LONG leg and low-priced names into the SHORT leg. "Short low-priced stocks" is a separately
compensated exposure, so **prior `ftd_pod` results must be read as possibly-price, not as
failure-to-deliver.**

## 3. The larger finding: the tradability guard never fired

The fix required re-checking `EXTREME_INTENSITY = 0.20`, since it was calibrated on the old scale.
The expectation was that it would now exclude too much or too little. The actual result:

| scale | fraction of names excluded by `EXTREME_INTENSITY = 0.20` |
|---|---|
| **old** (shares ÷ dollars) | **0.0000%** |
| **new** (dimensionless turnover) | **2.24%** |

**On the old scale the guard excluded nothing at all.** `exclude_extreme=True` was a no-op, so the
"tradable" book was identical to the untradable one — and the module docstring calls this guard
*"mandatory — this is how LOWVOL was correctly rejected"* and states the pod *"counts ONLY if the edge
survives in borrowable, liquid names"*. That test was never actually run.

This is the more serious defect of the two. A wrong denominator produces a wrong number; an inert
guard produces a **false assurance**, and false assurance is what lets a mirage through. It is the
same failure class as the vacuous PSD assertion and the recovery test that exercised a branch
production never takes.

## 4. Why the improvement is credible — and what still is not established

The suspicion going in was that a bugfix which *improves* a number is suspect, and specifically that
the 0.581 might be the unborrowable meme tail sneaking back in. That is now ruled out in the right
direction: the new figure was produced through a guard that **does** exclude (2.24%), while the old
0.105 was produced through one that excluded nothing.

Still open, and none of it is claimed here:

* **`EXTREME_INTENSITY = 0.20` is not derived.** On the new scale p99 intensity is 0.485, so 0.20
  lands near the 97th–98th percentile — defensible, but it landed there by luck, not by derivation.
  It should be set from the borrow-availability question it is meant to proxy.
* **In-sample.** No split-half or OOS halves here; `pod_admission` requires Sharpe > 0.20 in *both*
  OOS halves plus corr-to-ensemble ≤ 0.30. None of that has been re-run post-fix.
* **The PIT discipline is unchanged and untested by this work.** `LAG_MONTHS = 2` still needs the
  widen-the-skip check that distinguishes a real edge from lookahead.
* **Costs.** 0.581 is before the `COST_BPS = 10` turnover drag at ~40% leg churn per rebalance.

## 5. Verdict

The fix is correct on dimensional grounds **independent of what it did to performance**, which is the
only reason it is being kept — a fix justified by its effect on a backtest is a fit, not a fix.

`ftd_pod` is NOT admitted, NOT sealed, and NOT a lead to chase. Phase 4 closed on a discipline of not
re-opening searches on the back of encouraging numbers, and a 0.581 in-sample Sharpe from a bugfix is
exactly the kind of encouraging number that discipline exists to resist. What is recorded is: the old
result was confounded, the old guard was inert, and both facts invalidate prior claims about this pod
rather than establishing a new one.

Reproduce: `python scripts/measure_ftd_units_fix.py`
