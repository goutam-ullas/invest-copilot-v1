# Result — book:v2, the quality/value weight question

*2026-07-31 · readout against the registration committed at `sha 89903d03…` BEFORE the sweep ran*

## Verdict: NO SWITCH. The sealed book stays at `qv` 50/50.

The registration mandates publishing a negative with the same prominence as a switch, so this is that
document. Two independent reasons, either of which is sufficient.

---

## 1. The validity gate failed — diagnosed, and not a harness bug

The registration required the three placebo factors — quality, momentum, lowvol — to stay ~unchanged,
since the weight sweep does not touch them. They moved:

| placebo | prior | this run | drift |
|---|---|---|---|
| quality | 0.416 | 0.348 | −0.068 |
| momentum | 0.307 | 0.226 | −0.081 |
| lowvol | 0.266 | 0.238 | −0.028 |

**Cause: a stale baseline, not a broken harness.** The priors were computed with a flat **10bps on a
name-set delta**; this run uses the F9 cost model — **15bps on Σ|Δw| plus square-root impact at $50M
AUM**. All three moved *down*, and the magnitudes track turnover (momentum, the highest-turnover
factor, drifted most; lowvol, the lowest, drifted least). That is the signature of a uniform cost
increase applied to all specs.

So the run is internally consistent — all nine series share one pipeline — but it is **not comparable
to the prior landscape**, and the gate correctly caught that something had changed between
measurements. Recording this rather than waving it through: a gate that fires and is then explained
away is worth nothing, and the explanation here is checkable (re-run the placebos at 10bps
name-set-delta and they should reproduce 0.416 / 0.307 / 0.266).

## 2. The argmax fails the committed consistency requirements

The primary, as registered, is argmax-by-alpha over the sweep. That is **w_value = 1.0** (pure
value), alpha 2.00% at t = 3.39, deflated Sharpe **0.9717 at n_trials = 15 → passes**.

So the primary *clears*. The decision rule then requires consistency, and w = 1.0 fails it twice:

**Horizon — w = 1.0 wins only at the horizon the search used.**

| w_value | t @30d | t @90d | t @180d |
|---|---|---|---|
| 0.5 *(sealed)* | 2.42 | 3.32 | 4.27 |
| 0.8 | 2.83 | **3.81** | **4.76** |
| **1.0** | **3.39** | 3.47 | 3.46 |

**Size — w = 1.0 is the WORST in large-cap and the best in mid-cap.**

| w_value | t large | t mid |
|---|---|---|
| 0.5 *(sealed)* | **1.16** | 2.28 |
| **1.0** | **0.57** | **3.79** |

The pure-value result lives entirely in mid-caps and at one horizon. The registration anticipated
exactly this: *"a result present in only one slice is a weaker claim, not a stronger one."*

**Walk-forward does not pick it either.** Over the enlarged spec set, walk-forward selection chose
w = 0.8 in **206 of 223** months; w = 1.0 was never chosen.

Requirements 2 and 3 of the decision rule fail. **No switch.**

---

## What this does and does not say

**It does not say the F12 repair was unimportant.** Value's standalone improvement (0.478 → 0.769
Sharpe) is mechanistically established by the placebo experiment and stands.

**It does say the blend weight is not the free lunch it looked like.** Tilting harder toward value
raises the 30d full-universe alpha and simultaneously *degrades* large-cap performance and adds
horizon fragility. The 50/50 blend is more robust than the number that prompted the question.

## The finding I am flagging and NOT acting on

**w_value = 0.8 looks better than both 0.5 and 1.0** on the evidence here: best or near-best at 90d
and 180d, best in mid-cap, and walk-forward picks it 206/223.

**Switching to it now would be the same error in a new costume.** The registered primary was
argmax-by-alpha; that is 1.0, and it failed. Picking 0.8 *because the robustness tables happen to
favour it* is choosing on the outcome — precisely what §8 of the pre-registration named as the
failure mode to prevent, and it would be a sixteenth trial selected after seeing fifteen.

If 0.8 is to be considered, it needs its own registration (`book:v3`) with the family enlarged again
and, ideally, evidence that is not this sample. It is recorded here so it cannot be quietly
rediscovered later and presented as fresh.

## Reproduce

- registration: `app/evals/book_registry.V2_PRE_REGISTRATION` (`sha 89903d03…`, committed `055fbfc2`)
- sweep: `scratchpad/v2_sweep.py` — 6 weights × 3 horizons × 3 size slices + 3 placebos, one pass
- readout: `scratchpad/v2_analyze.py`, written before the sweep completed
