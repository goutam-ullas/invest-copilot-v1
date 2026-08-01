# Pre-registration — arbitrating fix C against realised outcomes

**Written and committed BEFORE any outcome statistic was computed.** The commit
that adds this file adds the harness (`app/evals/xe_fixc_outcome_panel.py`) and
the analysis script (`scripts/xe_fixc_panel_stats.py`) and nothing else; the
results land in a separate, later commit. That ordering is the only thing that
makes "pre-declared" checkable rather than asserted.

---

## 1. The question, and why the previous arbiter was the wrong one

`XE_INVERSION_GROWTH_REINVESTMENT` ("fix C", commit `194fd5df`, flag default
OFF) makes growth cost capital inside `implied_price`: reinvestment is
decomposed into maintenance (D&A as a share of revenue) plus growth capital
(Δrevenue ÷ sales-to-capital), disjoint by construction so growth is charged
exactly once. Without it, `capex` and `nwc` are fixed ratios of revenue that are
completely decoupled from the solved growth path `g_t` — growth is very nearly
free in the objective, which is a structural defect, not a calibration choice.

Fix C was rejected on 2026-08-01 because implied growth moved the "wrong way" on
the implied-vs-consensus gap (ABT 15.5→29.1, KO 20.3→30.0, T −6.3→+5.6).

**That rejection used the wrong arbiter.** The sign is correct and expected:
implied growth is the growth that makes DCF value equal *spot*, so making growth
costlier means a fixed price requires *more* growth. The consensus gap was
constructed to diagnose over-attribution in the tail; it says nothing about
whether the kernel's output is a better description of the world. A structurally
sound accounting identity was judged by a metric chosen for a different purpose.

**The question here is narrow and different: does enabling fix C make the
inversion's output MORE PREDICTIVE of realised forward returns?** Not whether it
moves the gap. Not whether it looks more sensible.

## 2. Panel

`xe_iter_context`, region `us`: 794 anchored inversions, 96 symbols, **9 annual
anchors** (2017-01-03, 2018-01-02, 2019-01-02, 2020-01-02, 2021-01-04,
2022-01-03, 2023-01-03, 2024-01-02, 2025-01-02), `realized_180d` and
`realized_365d` non-null on all 794. 73 of 96 symbols appear at all 9 anchors.

Outcome: `realized_365d`, computed by `rank_ic_iterate.build_context` via
`pit_backtest._matured_ret(conn, sym, region, anchor, spot, 365)` — the forward
365-day return from the anchor spot. Range on this panel: −0.730 to +7.813, i.e.
extremely right-skewed, which is why every statistic below is rank-based.

## 3. Arms

Fix C changes **only** `implied_price`. Everything upstream — PIT fundamentals,
spot, WACC, cohort priors, projection context — is unaffected. The harness
therefore builds each cell's context **once** and runs `_solve_regularized`
twice against it, toggling `expectations_inversion.XE_INVERSION_GROWTH_REINVESTMENT`
in-process. This guarantees a byte-identical context and isolates fix C exactly.

All other flags are pinned at their **live prod values** as read from the worker:
`XE_INVERSION_MARGIN_START_LATEST=1` (fix A), `XE_NWC_OPERATING_ONLY=1` (fix B),
`XE_INVERSION_QUALITY_*=0`. The harness calls with `apply_fix=False` — the
eval/seat convention, and the setting the cached panel itself was built under —
so buyback and exit-multiple stay off. Fix C is not gated on `apply_fix`, so this
is the correct place to toggle it. **No env var is set on any machine and nothing
is written to prod.**

> **`assumption_formation.build_pit_kernel` is NOT usable for this.** It builds
> `_Ctx` without `s2c` or `maint_pct`, both of which default to `None`, so the
> fix-C branch in `implied_price` can never fire through it. Measuring fix C via
> that entry point would have silently measured zero difference. `_invert` does
> pass them; the harness mirrors `_invert`.

Faithfulness is verified, not assumed: with fix C OFF the harness must reproduce
the deployed `invert_expectations` on a sample (`verify` subcommand).

## 4. Sample — PAIRED

A cell enters the primary analysis only if it produces a valid solve (converged
or a bounded cap, i.e. it passes the same gates `_invert` applies) under **both**
arms, and carries both `realized_365d` and a reference growth. **A cell that
drops under either arm is excluded from both.** A change that improves
correlation by discarding hard names has not improved anything; the paired
restriction removes that route, and drop-outs are reported separately either way.

## 5. Signals — declared now, with their expected signs

**PRIMARY — `value_gap`.** Re-price the firm's own trailing 5y revenue CAGR
(`rev_cagr_5y`, PIT) through the *arm-specific* kernel, holding the solved fade
shape and terminal margin, and compare to spot: `fv / spot − 1`. This is a value
gap in price units — the quantity the kernel exists to produce, and the one fix C
changes most directly, since the reinvestment charge lowers the value of a given
growth path. Positive = kernel says cheap ⇒ should earn MORE ⇒ **expected
Spearman vs `realized_365d` is POSITIVE**; skill ≡ +ρ.

**SECONDARY — `demand_gap` = `implied_5y_cagr − rev_cagr_5y`.** How much revenue
acceleration the price demands relative to what the firm has actually delivered,
in growth units. Positive = demanding ⇒ should earn LESS ⇒ **expected Spearman is
NEGATIVE**; skill ≡ −ρ.

**EXPLORATORY, not part of the decision rule — `implied_5y_cagr`** on its own.

The reference growth is the firm's own trailing CAGR rather than consensus
deliberately: consensus on this panel carries the vintage-mixing defect recorded
in the handover §6.2, and it is identical across arms in any case.

## 6. Statistic

Per anchor cohort `a`, Spearman ρ between the signal and `realized_365d` over the
paired cells in that anchor; skill `s_a` = ±ρ per §5. Headline = the equal-weighted
mean of `s_a` over the 9 anchors. The comparison is the paired difference
`Δ = mean(s_a^ON) − mean(s_a^OFF)`; **Δ > 0 means fix C helps.**

## 7. Effective n, and the honest limit of this panel

**The independent unit is the ANCHOR COHORT, not the cell.** All ~88 names in an
anchor share one 365-day market window, so their errors are strongly dependent —
2022 was a bear year for everything. Treating 794 rows as 794 observations would
overstate n by roughly two orders of magnitude. **Effective n = 9.**

Anchors are annual, so consecutive 365d windows are contiguous and essentially
non-overlapping; the anchor-overlap problem is therefore much smaller here than
the raw row count suggests. The residual dependence is symbol persistence (a name
recurs in up to 9 cohorts).

Uncertainty is reported three ways, all pre-declared:
1. **Block bootstrap over anchor cohorts** (10,000 draws, seed 20260801,
   cohorts kept whole) — the primary interval.
2. **Cluster bootstrap over symbols** (same settings) — the other dependence axis.
3. **Exact two-sided sign test** on the 9 anchor-level Δ's. With n = 9 the
   smallest attainable two-sided p is 0.0039 and 8-of-9 gives 0.039, so this test
   can only detect a near-unanimous effect. Stated up front so a null is not
   later read as a refutation.

**With 9 cohorts this panel has low resolving power. That is a property of the
data, and it is declared before the result, not offered afterwards as an excuse.**

## 8. Decision rule — fixed now

**ENABLE** `XE_INVERSION_GROWTH_REINVESTMENT` in prod only if ALL hold:
- (a) Δ on the **primary** > 0, and its 90% anchor-bootstrap CI **excludes 0**;
- (b) the **secondary** does not move materially the other way;
- (c) solver health does not degrade — no material rise under ON in drop-outs,
  `capped_at_bound`, or loss of `multi_driver` solves;
- (d) the improvement is not an artefact of sample composition (guaranteed by
  the paired restriction, and cross-checked on the `fixc_active` subset).

**DO NOT ENABLE** if Δ on the primary < 0 with a CI excluding 0, or if solver
health degrades materially under ON.

**INCONCLUSIVE — and this is an acceptable, reportable outcome — if:**
- Δ's CI straddles 0 (explicitly including Δ > 0 with a CI that straddles 0: a
  positive point estimate on 9 cohorts is not evidence); **or**
- the **OFF arm itself shows no measurable skill** (its own CI straddles 0). If
  the baseline signal does not predict returns at all, the panel has no power to
  rank two versions of it, and no amount of Δ arithmetic fixes that. This is
  checked and reported for both arms; **or**
- fix C barely moves the within-anchor ORDERING (reported as the off-vs-on rank
  correlation of the primary signal). A rank statistic cannot distinguish arms
  whose rankings coincide.

## 9. Pre-declared threats to validity

- **Common-mode non-PIT elements.** `_compute_wacc` reads the current ERP /
  macro panel / beta and is **not** anchor-aware; cohort base rates are likewise
  fitted on full history. These are documented leaks in the *level* of any single
  arm. They are byte-identical across arms (one shared ctx), so they cannot
  manufacture a paired difference, but they mean the absolute skill numbers are
  optimistic and must not be read as a live-tradeable IC.
- **PIT is verified, not trusted.** The harness independently records the date of
  the price row actually used for spot, the newest `filed` date the extractor was
  allowed to see, and the count of `company_facts` rows the anchor filter
  *excluded* — a non-zero exclusion count proves the filter is load-bearing
  rather than vacuous. It also compares the harness spot against the panel spot
  that `realized_365d` is based on, since a mismatch would mis-align signal and
  outcome.
- **Fix C is inert on some cells** (missing D&A or invested capital, or a
  sales-to-capital ratio outside `[0.2, 12.0]`). Those cells are byte-identical
  across arms and dilute Δ toward 0. Counted, and re-run on the active subset.
- **Multiplicity.** One primary, one secondary, one exploratory, three
  uncertainty treatments — all fixed here. The verdict rests on the primary.

## 10. What this cannot settle

A negative or inconclusive result does **not** show the reinvestment identity is
wrong. Growth being free in the objective remains a structural defect of the
kernel. It would show only that, on this panel, charging for it does not measurably
improve the ranking of forward returns — which is the evidence available, and the
evidence the decision to flip a prod flag should rest on.
