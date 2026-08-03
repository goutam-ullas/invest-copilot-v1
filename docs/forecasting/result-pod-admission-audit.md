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

**(b) ~~The bar is unachievable, not discriminating.~~ — RETRACTED, see §7.** `restatement-v2` already states that **no pod in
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
2. ~~**Re-derive `ALPHA_MIN_DSR` from achievable power**~~ — **RETRACTED (§7).** The bar is
   achievable; the pods are too weak to reach it. Lowering it would launder multiplicity.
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

---

## 7. Correction — §3(b) and §4.2 were WRONG. The bar is achievable.

§3(b) argued `ALPHA_MIN_DSR = 0.95` might be "unachievable, not discriminating", and §4.2 recommended
re-deriving it from achievable power, by analogy with `EXTREME_INTENSITY`. **Both are withdrawn.**

The analogy fails. `EXTREME_INTENSITY` was a hand-picked constant proxying a physical quantity (borrow
difficulty), so deriving it from Reg SHO was a genuine improvement. **DSR at 0.95 is a significance
threshold** — the probability the observed Sharpe reflects skill rather than the best of `n_trials`.
Lowering it to admit pods is not re-derivation, it is **multiplicity-laundering** — precisely what
invariant #12 forbids: *"the number of things you tried is a parameter of your result."*

**Measured** (Gaussian returns, `n_trials=22`, no skew/kurtosis penalty, i.e. an OPTIMISTIC bound):

| standalone Sharpe | DSR @ n=250mo | DSR @ n=300mo | DSR @ n=1000mo |
|---|---|---|---|
| 0.30 | 0.40 | 0.32 | 0.72 |
| 0.40 | 0.50 | 0.29 | 0.95 |
| 0.60 | 0.68 | 0.82 | 1.00 |
| **0.80** | **0.92** | **0.96** | 1.00 |
| 1.00 | 0.99 | 0.99 | 1.00 |

**A pod needs standalone Sharpe ≈ 0.8–1.0 to clear DSR 0.95 on the ~21–25 years of monthly data this
programme has.** Our admitted pods measure **0.10–0.42**. At S = 0.4 you would need ~83 years.

So the correct reading is **§3(a), not §3(b)**: the roster is genuinely not statistically
distinguishable from the best draw of 22 trials. The gate is doing its job.

### But there is a real category error, and it is not in the bar

`pod_admission_routed` already routes `hedge` away from a Sharpe test, because *"insurance is expected
to bleed in calm markets, and scoring it on Sharpe is a category error."* That reasoning has not been
extended one step further.

The powered validation is explicit that the diversifier pods are **not** Sharpe boosters:

> "The pods are **drawdown/regime INSURANCE, not Sharpe boosters**… floored 9-pod ~1.54 only MATCHES
> qv-alone (~1.56) on Sharpe — pods = ~40% vol/maxDD reduction (RISK insurance)."

So the `alpha` role applies a **standalone-Sharpe significance bar to instruments whose measured job
is correlation contribution.** That is the same category error the `hedge` role already fixes, one
rung down. The implication is a **third role** — `diversifier`, judged on leave-one-out correlation
contribution, tail-ρ behaviour and vol/maxDD reduction — **not a lower Sharpe bar.**

Under the current two roles the honest position stands: **7 of 8 pods are not admissible on the
evidence**, and the fix is either better pods or a role that tests what they are actually for.
