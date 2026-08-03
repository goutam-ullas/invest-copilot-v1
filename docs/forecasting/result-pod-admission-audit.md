# Result: the admission gate is DISCONNECTED — and when connected, admits 1 of 8

*2026-08-03 · plan item D / blocker "no pod retirement" · `scripts/audit_pod_admission.py`*

## 1. The defect

`combined_book.pod_admission_routed` is a well-built, **fail-closed** gate:

```python
unresolved = [c["check"] for c in checks if c["passed"] is None]
failed     = [c["check"] for c in checks if c["passed"] is False]
admit      = not failed and not unresolved
# "INCOMPLETE — could not evaluate ...; absence of evidence does not admit"
```

**It is invoked only from `tests/test_measurement_guards.py`.** A call-site scan of `app/` and
`scripts/` returns **zero callers**. The live roster (`deterministic_multistrat_specs`) is a
hardcoded list whose only automated filter is `drop_de_admitted`.

So: the roster was admitted under earlier, looser numbers; `restatement-v2-2026-07-31` then re-measured
everything on total-return prices with leave-one-out correlations and deflated Sharpe at n_trials=22;
and **nothing re-tested the book against the raised bar.**

This is the third guard in this codebase found to exist, be correct, and not bind — after the inert
tradability guard (excluded 0.0000% of names) and the admission flag that never read its own OOS
halves. *The gate being right is not the same as the gate being wired.*

**A methods note, because it bit me here too:** my first wiring check was
`"pod_admission_routed(" in src`, which matches the **definition** in `combined_book.py` and reported
the gate as wired. Corrected to a call-site regex excluding `def `. Same definition-vs-call confusion
that produced the other vacuous guards — committed while writing the tool that documents them.

## 2. Result — the roster against its own gate

Bars: `ALPHA_MIN_DSR = 0.95`, `ALPHA_MAX_CRISIS_LOSS = −0.25`, `FAIR_WEATHER_DELTA = 0.20`.
Inputs are `restatement-v2`'s own measured values.

| pod | role | verdict | failing checks |
|---|---|---|---|
| `long_vol_tail_mt` | hedge | **ADMIT** | — (crisis-verified) |
| `fx_carry` | alpha | FAIL | `not_fair_weather`, `deflated_sharpe` |
| `merger_arb` | alpha | FAIL | `deflated_sharpe`, `no_crisis_worse_than_limit` |
| `credit_carry` | alpha | FAIL | `deflated_sharpe` |
| `futures_trend` | alpha | FAIL | `deflated_sharpe` (+ stress unresolved) |
| `cot_positioning` | alpha | FAIL | `deflated_sharpe` (+ tail-ρ, stress unresolved) |
| `country_rotation` | alpha | FAIL | `deflated_sharpe` (+ tail-ρ, stress unresolved) |
| `macro_rotation` | alpha | FAIL | `deflated_sharpe` (+ tail-ρ, stress unresolved) |

**1 of 8 admits.** The pod with the *worst* standalone Sharpe (`long_vol_tail_mt`, −0.032) is the only
survivor — which vindicates the role routing. Judging a hedge on Sharpe was a category error, and the
role-routed gate is the thing that gets it right.

## 3. The two-sided reading — do NOT read this as "seven bad pods"

Two explanations fit, and honesty requires holding both:

**(a) The roster is unjustified under current evidence.** Defensible for `fx_carry` (tail-ρ
−0.213 → **+0.246**, a Δ of +0.459 against a 0.20 tolerance — it diversifies in calm and converges in
crisis) and for `merger_arb` (**GFC −43.2%** against a −25% limit).

**(b) The bar is unachievable, not discriminating.** `restatement-v2` already states that **no pod in
the programme clears a multiplicity-corrected Sharpe bar at 95%** — best is `merger_arb` at 0.870. So
`ALPHA_MIN_DSR = 0.95` rejects the entire universe by construction. **Six of the seven failures are
`deflated_sharpe` alone.**

That is the N3 pattern again: a threshold taken from aspiration rather than from achievable power,
which then kills arms without discriminating between them. The N3 precedent is explicit — a 0.90 gate
on an IR difference of ~0.16 needed **~43 years** of monthly data.

**The distinguishing evidence is that only TWO pods fail on something other than DSR.** Strip
`deflated_sharpe` and the gate admits six of eight. So the gate as currently parameterised is mostly
measuring one thing, and that thing is set above what this data can produce.

## 4. What follows

1. **Wire the gate.** A gate invoked only by tests governs nothing. It should run against the live
   roster on a cadence and its verdict recorded, whatever the verdict is.
2. **Re-derive `ALPHA_MIN_DSR` from achievable power** before using it to retire anything — exactly
   as `EXTREME_INTENSITY` was re-derived from Reg SHO rather than hand-held at 0.20. A bar that
   rejects the entire universe is not yet evidence about any member of it.
3. **Then** retire on the checks that discriminate: `fx_carry` on fair-weather, `merger_arb` on the
   crisis limit. Those two do not depend on the DSR bar at all.
4. **Resolve the four `unresolved` pods** — tail-ρ and stress were never supplied for
   `cot_positioning`, `country_rotation`, `macro_rotation`, `futures_trend`. Under fail-closed that
   blocks admission, correctly: absence of evidence does not admit.

## 5. Status

**This is a report, not a retirement.** No pod was removed and no book changed. Retirement is a
decision that should follow §4.2, not precede it.

Reproduce: `python scripts/audit_pod_admission.py`

---

## 6. Addendum — plan item D ("tail-aware allocation") is CLOSED, not built

The plan proposed replacing average-ρ with tail-ρ in the allocator. Checking before building killed
the item, and the check is the point: **it was wrong in three ways.**

| plan claim | reality |
|---|---|
| tail-ρ needs building | **exists** — `tail_risk.tail_conditional_corr`, and it gates admission via `not_fair_weather` |
| the allocator uses average-ρ | it uses **inverse-vol** (`inv = 1.0/vols[p]`) — correlation-blind, not average-ρ |
| `drawdown_stop_weights` sits on a non-sealed parallel track | **already sealed** as `multistrat_det_ec_ds` |

And the lever itself is measured done. From `breadth-gap-closure-plan`:

> "the **ALLOCATOR IS DONE** (book at ~90–95% of its ρ=0 ceiling √Σs² ≈ 1.86; **no reweighting adds
> Sharpe** — covariance-Markowitz / regime / meta-ensembling all **DEAD ENDS**, worse-or-overfit)"

Five allocator tracks are already sealed and being arbitrated by the forward ledger: equal-capital,
mean-variance, floored mean-variance, drawdown-stopped, and vol-targeted. A tail-ρ allocator would be
a **sixth** variant on a lever with an explicit dead-end verdict — the re-cutting this programme
forbids everywhere else.

**What survives from item D is this audit** (§1–5): the disconnected gate. That is a real defect and
it is not an allocator change.

The generalisable lesson: *the plan's own "explicitly NOT: MVO (killed)" clause should have extended
to the whole allocator family.* Writing a plan is not the same as checking it.
