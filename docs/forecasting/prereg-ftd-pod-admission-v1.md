# Pre-registration: `ftd_pod` admission test (first VALID run)

*2026-08-03 · written BEFORE deriving the threshold or running the gate*

## 1. Why this is a completion, not a re-cut

Phase 4 closed NO-GO on a discipline of not reopening searches on the back of encouraging numbers.
This test is not that, and the distinction is load-bearing:

* **Re-cutting** = taking a dead result and slicing it until something survives. Forbidden.
* **Completing** = running an ALREADY-REGISTERED hypothesis through its ALREADY-STATED gate, for the
  first time validly.

`ftd_pod` was registered with a stated hypothesis (high FTD intensity → negative forward returns), a
stated gate (`pod_admission`: corr-to-ensemble ≤ 0.30 AND net Sharpe > 0.20, in BOTH OOS halves, plus
the tradability guard), and stated PIT discipline (`LAG_MONTHS = 2`). **None of it was ever actually
tested**, because:

* the signal was ~half a price factor — Spearman(old intensity, price) = **−0.54**; and
* the tradability guard excluded **0.0000%** of names, so `exclude_extreme=True` was a no-op and the
  "tradable" book was identical to the untradable one.

So this is not a second attempt at a failed hypothesis. It is the first attempt at an untested one.
`n_trials` is unchanged: no new cut is being introduced.

## 2. The threshold must be derived WITHOUT looking at returns

`EXTREME_INTENSITY = 0.20` currently sits near p97–98 of the new scale **by luck**. If it is set after
seeing performance it becomes the fit and the entire exercise is worthless. It is therefore derived
from an EXTERNAL definition of the thing it proxies — borrow difficulty — before the gate is run.

**Primary anchor — Reg SHO.** The SEC defines a *threshold security* as one with fails-to-deliver of
**≥ 0.5% of shares outstanding** (and ≥ 10,000 shares) for five consecutive settlement days. That is a
published regulatory line for persistent delivery failure, and threshold securities are precisely the
hard-to-borrow names the guard exists to exclude. Nothing about it is estimated by me.

Procedure: for each (symbol, month), compute `FTD_shares / shares_outstanding` using PIT
`sharadar_sf1.sharesbas` (`datekey <= month start`). Flag Reg-SHO-like names (≥ 0.5%). Then read off
the value on the pod's own `FTD / share-ADV` scale that best separates flagged from unflagged names.
That mapping uses **no returns**.

**Cross-check — FINRA.** `finra_short_interest.days_to_cover` is a direct borrow-difficulty measure.
Limitation stated up front: only ONE settlement date exists (2026-06-15), so it is a single recent
cross-section and cannot calibrate a historical constant on its own. It is used ONLY to sanity-check
the level Reg SHO produces, never to set it.

**Committed in advance:** the derived threshold is used as-is. If it turns out to exclude an
implausible fraction (say >20% or <0.1%), that is REPORTED as a failed derivation — it is not
hand-adjusted toward something that performs better.

## 3. The gate — unchanged from the original registration

| criterion | bar |
|---|---|
| corr to combined ensemble | ≤ 0.30 |
| net Sharpe (after `COST_BPS = 10`) | > 0.20 |
| **in BOTH OOS halves** | required |
| tradability guard | must be ACTIVE (non-zero exclusion) and the edge must survive it |
| PIT check | widen `LAG_MONTHS`; if the edge dies, it was lookahead |

**Leg attribution is decisive, not decorative.** The docstring already commits to it: if the whole
edge is the untradable short leg, the pod is a MIRAGE. That test is now meaningful for the first time
because the guard actually excludes something.

## 4. Decision rule, fixed now

* **Passes every criterion** → the pod is ADMITTED and gets a sealed forward track. Not capital.
* **Fails any criterion** → RECORDED as measured and the pod stays out. **No re-derivation of the
  threshold, no alternative lookback, no subgroup.** One run, one verdict.
* **Guard still inert after derivation** (excludes ~0%) → the test is INVALID, not passed. Report and
  stop.

## 5. Stated in advance so it cannot be claimed afterwards

* The in-sample Sharpe of 0.581 measured during the bugfix is **not** evidence for admission. It was
  a diagnostic of the fix, computed over the full period with no OOS split.
* A single monolithic backtest number is not the gate; **both halves** are.
* Costs at ~40% leg churn per rebalance are material and are inside the bar, not outside it.
* If the pod passes, that is one pod clearing a pre-registered gate — not a validated strategy, and
  the forward track is what arbitrates.
