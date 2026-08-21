# Result — one band, used by both the scorer and the verdict derivation

**2026-08-22 · workstream 5 (the claim contract) · no LLM spend · no live verdict changes.**

Closes the sequencing gate declared in `result-ws5-view-derivation-coherence-2026-08-21.md`:
*vol-scale `_VIEW_BAND_PCT` before enabling `LA_RECONCILE_VERDICT`.*

## What was wrong

Two fixed bands, in two places, doing the same job:

| | band | used for |
|---|---|---|
| `analyst_calibration._HOLD_HIT_BAND` | ±5% | scoring a NEUTRAL after the fact |
| `analyst_tools._VIEW_BAND_PCT` | ±10% | **deriving the headline verdict** |

Both constant across every name and every horizon, against a measured per-name spread of
**14.4×** (p10 2.4% → p90 34.8% mean |excess 3m move|, 151 names). And they disagree with each
other by 2×, so a verdict could be derived as directional and then scored against a band half
its width.

## What shipped

`analyst_tools.view_band(daily_vol, horizon_days) -> (band, basis)`, delegating to
`verdict_band.neutral_band`. `_derive_view` takes optional vol/horizon and uses it.

**Callers passing neither are byte-identical to before.** The flag is off; no live verdict
changes.

### Why it still falls back, and labels when it does

A vol-scaled band needs a volatility **and a horizon**. The targets this derivation consumes
are undated blends of a 5y DCF, NTM multiples and 12m street PTs — so a horizon is frequently
absent. Rather than invent one, the legacy band is used and **labelled `fixed_legacy`**, so
rows that could not be scaled are identifiable rather than silently mixed with rows that could.

That label is the mechanism that makes the third workstream-5 item tractable: once verdicts
carry `fixed_legacy` vs `vol_scaled`, the undated-target problem stops being an argument and
becomes a count.

## What it changes, concretely

An **+8% expected move** — about 1.7σ for a 12%-vol name and 0.3σ for a 70%-vol one:

| name | vol-scaled band | verdict | legacy verdict |
|---|---:|---|---|
| calm, 12% ann | ±4.8% | **POSITIVE** | NEUTRAL |
| volatile, 70% ann | ±28.0% | **NEUTRAL** | NEUTRAL |

The fixed band called both NEUTRAL. On the calm name that discards a nearly-2σ signal; on the
volatile one it would have called noise directional had the move been 11%. **A single constant
is wrong in both directions at once**, which is why widening or narrowing it was never the fix.

## Standing

- `LA_RECONCILE_VERDICT` **unchanged, still off.** The gate it was waiting on is now closed, so
  enabling it is a decision rather than a hazard — but it needs a σ source wired into the
  finalize path first, or every row derives as `fixed_legacy` and nothing improves.
- `_HOLD_HIT_BAND` **unchanged.** Re-scoring the 1,659 existing rows under a new band is a
  re-definition, not an improvement, and those rows were scored under the old one.
- 17 band tests; 72 tests across the inversion, driver-map and layer-1 suites still pass.

## The remaining item, now well-posed

Undated targets. A band needs a horizon; a horizon needs a target that declares one. The
`fixed_legacy` label turns that from a design argument into a measurement: run the derivation
across the cohort and count how many rows can supply a horizon at all. That count is the size
of the problem, and it is free to obtain.
