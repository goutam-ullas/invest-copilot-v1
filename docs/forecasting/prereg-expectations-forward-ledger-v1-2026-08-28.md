# Forward pre-registration — the expectations layer

*2026-08-28 · REGISTERED BEFORE THE BUILD · follows `analytical-core-architecture-v1-2026-08-28.md` (v1.1) and `phase21-authored-vs-frontier-result-2026-08-28.md`*

**Nothing published to users changes on the strength of this document.** It exists so
the build can proceed without waiting on measurements that only an earnings season can
settle. Every bar below is fixed now, before the first row accrues, precisely so an
attractive result cannot be argued into a pass afterwards.

---

## 1. Why these cannot be settled first

Four questions about the expectations layer resolve only against realised fundamentals:
whether triggers fire on the business or on price, whether the judgment layer beats the
prior it displaces, whether an off-frontier disagreement was right, and whether the
base rate licenses the disagreement. None can be backtested, for the reason recorded in
`multibagger-llm-analyst-and-cutoff-trap`: an LLM asked about a historical window has
already read the outcome, and the contamination scales with model size. Forward is the
only clean arbitration.

Waiting for them serially would idle the build for a year. The repo's own precedent —
the theme forward ledger, the Arm C track, the A1 prop book — is to **seal the claim,
start the clock, and keep building**. That is what this does.

Which measurements block and which do not:

| | Blocks the build | Why |
|---|---|---|
| Phase 2.1 authored-vs-frontier | ran first — **returned 63%** | costs an afternoon |
| §3.3 K-replicate variance eval | **yes, pre-ship** | costs a day and some LLM spend, not a quarter |
| Everything in §2 below | **no** | needs an earnings season; pre-registered instead |

### When each clock actually starts

Registering a claim does not start its clock — the row it writes has to exist first.

| Claim | Starts at | Blocked on |
|---|---|---|
| **R1** trigger quality | build **Phase 1.1** — one flag | nothing; can start today |
| **R2** judgment beats prior | build **Phase 2.6** | two rows per run in `assumption_ledger` |
| **R3** off-frontier calibration | build **Phase 2.6** | typed `position` (2.3) + the ledger |
| **R4** reachability licensing | after R3 accrues | R3 |

This makes Phase 2.6 — the cheapest item in the whole plan — sit on the forward
ledger's critical path. Every week it slips is a week of calibration that never
compounds, and unlike the product work it cannot be caught up later.

---

## 2. Registered claims and their bars

Each row is sealed on registration. Bars are absolute and stated before any data.

### R1 — Trigger quality

**Claim.** When `XE_SCENARIO_TRIGGERS_ENABLED` is turned on, the falsifiers that fire
are claims about the *business*, not about the price.

**Metric.** Of all rows written to `scenario_triggers` in the first full earnings
season, the fraction whose `metric` is a business observable (revenue, margin, segment
revenue, guidance) rather than `price_return`.

**Bar.** **≥ 60% business observables.** Below that, the `_DRIVER_META` driver→observable
map is rebuilt before any Phase 3 surface work ships on top of it. Between 60% and 80%
the map is repaired but the surface proceeds. `wacc` and `g_term` both map to
`price_return` today, so any name whose dominant tail driver is the discount rate
produces a price falsifier by construction — this measures how common that is.

**Resolves.** First full earnings season after enablement.

### R2 — Judgment beats the prior

**Claim.** The LLM layer's authored point predicts realised fundamentals better than
the prior-only point it displaces.

**Method.** Two rows per run in `assumption_ledger` (§3.3): the authored point and the
prior-only point, resolved against realised revenue and margin at
`base_period_end + N years + _FILING_LAG_DAYS`. The prior-only point **is** the naive
seat; `forecast_aggregator._fetch_cell_skill` / `_seat_weight` already score against it.

**Bar.** Authored must beat prior-only on pinball loss in its `(sector, horizon)` cell,
across **≥ 30 resolved pairs**, at **p ≤ 0.10** on a paired bootstrap. Failing that, the
judgment layer is down-weighted to zero by the existing seat mechanism — no new code, no
argument.

**Resolves.** Rolling, from the first `N`-year anniversary onward.

### R3 — Off-frontier calibration

**Claim.** When we published *"we do not believe this price is reachable"*, realised
growth landed on our side of the gap.

**Rationale.** §4.1 — the off-frontier population resolves fastest and cleanest, because
the gap is stated in advance and has a named counterparty (the price). Phase 2.1
measured a 37% off-frontier rate under the current architecture, so the cohort is not
thin.

**Metric.** Of positions published `off_frontier`, the fraction whose realised trailing
growth at resolution sits closer to our authored value than to the nearest edge of the
price-consistent range.

**Bar.** **> 50%**, across **≥ 25 resolved positions**. At or below 50% the disagreement
carries no information and off-frontier positions stop being published as a headline —
they become a footnote on the required path.

**Resolves.** Rolling; a few prints per name.

### R4 — Reachability licensing

**Claim.** §2.4a's burden-flip is real: disagreements against a *high-percentile*
requirement resolve better than disagreements against an ordinary one.

**Metric.** R3's hit rate, split by the reachability percentile of the price's
requirement at publication — `≥ p90` vs `< p75`.

**Bar.** Directional only, **≥ 40 resolved positions** total. A gap of **≥ 15pp in hit
rate** in the predicted direction supports the burden-flip. A gap in the *opposite*
direction refutes it, and the percentile stops licensing anything — it is then decoration
and §2.4a's asymmetry is removed.

**Resolves.** Rolling, after R3.

---

## 3. Kill criteria, fixed now

- **R1 < 40% business observables** → triggers are a price alarm wearing a fundamentals
  label. Turn them off, rebuild `_DRIVER_META`, re-register.
- **R2 fails at n ≥ 30** → the judgment layer does not earn its seat. Ship Track A alone
  (§3.3 already names this as the acceptable outcome, and it is the more defensible
  product).
- **R3 ≤ 50% at n ≥ 25** → demote off-frontier from headline to footnote.
- **Any bar moved after data has been inspected** → the affected claim is void and
  re-registers from zero.

---

## 3b. Amendment 2026-08-29 — what the 2.7 gate changed here

The gate ran and its root cause (`gate27-root-cause-harness-not-ordering-2026-08-29.md`)
touches this registration in one place and leaves the rest intact.

**R2 is unaffected in substance but its clock has not started.** R2 scores the
authored point against the prior-only point. Under the rebuilt contract (§2.2a) the
authored point is still produced — by direction + mechanism with an engine-sized
step rather than by a model-supplied magnitude — so the comparison is unchanged.
What changed is that no judgement layer is yet fit to author, so R2 accrues
prior-only rows and nothing to compare them with until Phase 2.8 lands. Recorded so
the gap is visible rather than read later as missing data.

**R1, R3 and R4 are untouched.** R1 needs triggers, which are built. R3 and R4 need
`position` and the two-row ledger, which are built. None depends on how the notch
magnitude is arrived at.

**Nothing is re-baselined and no bar moves.** 2.7's own result stands as recorded —
a pass on a metric that measured the wrong thing — and its successor 2.9 is
registered in the plan, not here, because it gates a build rather than accruing
forward evidence.

## 4. What is frozen

- `_DRIVER_META`, as built at enablement.
- The kernel: `kernel_id` is stamped on every published row (§7 Phase 0.2). A kernel
  change **forks the ledger** rather than continuing it — the ~70× kernel sensitivity
  over price makes a silent kernel change indistinguishable from a result.
- `cohort_snapshot_id` on every percentile, for the same reason.
- The κ = 0.5 on-frontier clip, until the §3.3 dispersion measurement sets it.

## 5. What this does not claim

That the architecture is right. Phase 2.1 tested one link and returned 63%; these four
test whether the layer is worth its cost once it is running. If R2 and R3 both fail, the
correct reading is that the deterministic expectations read is the product and the LLM
layer is ceremony — which the design already anticipates and which would still be a
result worth having.
