# Result — the undated-target problem is an expectations-engine problem, not a Lead Analyst one

**2026-08-22 · workstream 5 · 523 stored verdicts with a thesis · zero LLM spend.**

The `fixed_legacy` label added yesterday turned "targets are undated" from a design argument
into a count. Here it is.

## The count

| model_version | carries a horizon | share |
|---|---:|---:|
| `lead_analyst:v1` | 62 / 69 | **90%** |
| `hybrid:v1` | 1 / 1 | 100% |
| **`expectations_engine:v1`** | **0 / 449** | **0%** |
| `etf_verdict_*` | 0 / 4 | 0% |
| **total** | **63 / 523** | **12.0%** |

`time_to_catalyst_days`, read from `thesis_json.checklist`.

## What that relocates

The problem was framed — by me, in the coverage review and again in the architecture doc — as
*"targets are undated blends of a 5y DCF, NTM multiples and 12m street PTs."* That framing
points at the Lead Analyst's blending logic.

**The Lead Analyst declares a horizon 90% of the time.** The blend may still mix horizons
internally, which is a separate defect, but the LA is not the reason verdicts are undated.

**The expectations engine declares one 0% of the time, across 449 rows.** And per
`hybrid-per-symbol-research`, the XE engine is the **live per-symbol read** — the zero-LLM path
that actually serves the product. The Lead Analyst is throttled pre-launch.

So the engine that serves users publishes **449 verdicts with no horizon at all**, while the
engine that declares one 90% of the time serves 69. Aggregate coverage of 12% is not a blend of
two partial solutions; it is one engine at 90% and the live one at zero.

## Consequence for the band work

The vol-scaled band needs a volatility **and a horizon**. On today's data:

- enabling it across the cohort derives **88% of rows as `fixed_legacy`** — no improvement
  where it matters;
- on the **live path specifically it would be 100% `fixed_legacy`**, because XE supplies no
  horizon at all.

**The vol-scaled band cannot reach users until XE declares a horizon.** That is the blocker, and
it is now precisely located rather than distributed across a vague "undated targets" complaint.

## Why XE has no horizon, and what a fix would have to decide

XE is a reverse-DCF inversion. It produces a *fair value* — a level, not a dated forecast. There
is no natural horizon in the construct: the DCF runs 5–10 years, the implied bar is a 5-year
CAGR, and the published target is a present fair value. Asking "by when?" has no answer inside
the model.

That makes this a genuine design decision rather than a wiring gap:

1. **Declare a scoring horizon by convention** — e.g. score every XE target at 12 months, stated
   on the verdict. Cheap, honest, and makes the claim falsifiable, but the horizon is asserted
   rather than derived.
2. **Publish the fair value without a directional verdict** — a level with no date is a
   legitimate output; it simply cannot carry POSITIVE/NEGATIVE, which is a claim about a period.
3. **Give XE a convergence assumption** — model how long the gap is expected to close over.
   Most principled, most work, and the assumption would itself need scoring.

Option 1 is the smallest change that makes the live path's verdicts scoreable at all. Option 2
is the most defensible and would remove ~449 directional claims from the product.

**Not my call.** Both change what users see, and the second changes what the product asserts.

## Standing

Nothing enabled. `_HOLD_HIT_BAND`, `_VIEW_BAND_PCT` and `LA_RECONCILE_VERDICT` are unchanged.
Workstream 5's remaining work is now one decision rather than three items, and the decision is
about the expectations engine rather than the Lead Analyst.
