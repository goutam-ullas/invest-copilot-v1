# Result — XE's claim horizon is persisted; the "undated" reading was my error

**2026-08-22 · workstream 5 · additive, no verdict changes, no product changes.**

## The correction, first

`result-ws5-horizon-coverage-2026-08-22.md` reported 0/449 XE verdicts carrying a horizon and
concluded:

> XE is a reverse-DCF inversion producing a fair *value* — a level, not a dated forecast.
> "By when" has no answer inside the model.

**That was wrong**, and it led to a recommendation (publish the fair value without a directional
verdict, removing ~449 claims) that would have destroyed real information.

Tracing the actual chain:

```
forecast_aggregator.aggregate(..., horizon_days=_LEDGER_HORIZON_DAYS=365, ...)
  → widened_q            the 365-day distribution
  → _p_beat_sector()     "the publishable probability the name BEATS its sector over the horizon"
  → calibrate_probability()
  → p_beat_pct → _view_from_conviction() → POSITIVE / NEGATIVE / NEUTRAL
```

**XE's view has always been a 365-day, sector-relative claim.** The horizon is a module
constant, configurable via `XE_LEDGER_HORIZONS`, and it is passed into the aggregation that
produces the distribution the verdict is derived from.

The count was right — no stored row carried a horizon. The inference from it was wrong: the
horizon was missing from the **row**, not from the **model**. Those are very different defects,
and only one of them justifies removing claims.

I also mischaracterised the verdict itself. It is not a fair-value-gap call. It is a
**calibrated P(beat sector) over a year** — dated, benchmark-relative, and arguably better
specified than the Lead Analyst's undated target blend.

## What shipped

Three keys on `thesis_json.checklist` for every XE verdict:

| key | value | meaning |
|---|---|---|
| `claim_horizon_days` | `_LEDGER_HORIZON_DAYS` (365) | the period the claim is evaluated over |
| `claim_horizon_basis` | `xe_ledger_horizon` | where the horizon came from, so it is traceable |
| `claim_reference` | `sector` | what the claim is relative to |

Additive. No verdict, target, conviction or rendered field changes.

### Deliberately not `time_to_catalyst_days`

The Lead Analyst's `time_to_catalyst_days` is a per-name judgement about **when a catalyst
lands**. This is the horizon the claim is **evaluated over**. Fusing them into one key would
make two engines answering different questions look directly comparable — and a downstream
scorer would silently treat an LA catalyst estimate as a scoring window.

The value is written as the constant itself, not a literal `365`, and a test pins the two
together so they cannot drift.

## What this unblocks

| | before | after |
|---|---|---|
| XE rows carrying a horizon | 0 / 449 | **all of them** |
| vol-scaled band on the live path | 100% `fixed_legacy` | computable |
| XE verdicts scoreable | no | **yes — 365d, vs sector** |

The 449 claims are kept and become scoreable, which is the opposite of what the previous
recommendation would have done.

## A note on the instrument, since it is the third instance today

The test guarding "XE must not overload `time_to_catalyst_days`" first searched the module
source for the bare string — and failed on the explanatory comment sitting directly above the
code it was checking. It now matches the key assignment `"time_to_catalyst_days":`.

Three instrument defects today, all the same shape: `set_channels` skipping a missing channel
silently, `sabotage()` testing the baseline rather than the channel under test, and a test that
could not tell code from prose. Each would have produced a confident, clean, wrong answer. The
pattern is worth naming: **an instrument that cannot fail has not been shown to work**, and the
cheapest way to check is to make the thing it guards actually break.

## Standing

`_HOLD_HIT_BAND`, `_VIEW_BAND_PCT` and `LA_RECONCILE_VERDICT` all unchanged. Existing stored
rows do not gain the keys until the XE pipeline re-runs for those symbols — deterministic and
zero LLM spend, but it is a run someone has to trigger. 19 band tests; 72 expectations tests
pass.
