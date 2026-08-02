# Fix C arbitrated against realised outcomes — RESULTS

Pre-registration: [`fixc-outcome-arbitration-prereg.md`](fixc-outcome-arbitration-prereg.md),
committed in `f29fbba2` and pushed to `origin/main` **before** any outcome
statistic was computed. Nothing below deviates from it.

---

## VERDICT

**DO NOT ENABLE `XE_INVERSION_GROWTH_REINVESTMENT` in prod.**

The decision is made by **solver health**, pre-declared condition (c), and it is
not close: enabling fix C destroys the invertibility of **238 of 736** cells
(−32%), uniformly across all nine anchors. It is not a marginal degradation and
it is not a matter of judgement.

**Separately, and worth stating on its own: the outcome panel is INCONCLUSIVE.**
It cannot arbitrate the identity, because **neither arm's value gap predicts
forward returns at all** on this panel — both arms' skill intervals straddle
zero. That fires the second pre-declared inconclusive route verbatim: a panel
with no baseline signal has no power to rank two versions of it. The Δ is
positive (+0.022) and its interval straddles zero, which the pre-registration
declared in advance is *not* evidence.

**This does not refute the reinvestment identity.** Growth being nearly free in
the objective remains a real structural defect of the kernel. What is refuted is
this *implementation* of the charge. §4 identifies the specific defect, and it is
repairable.

---

## 1. The rejection this re-opened was right to be re-opened

Fix C was rejected on 2026-08-01 because implied growth moved the "wrong way" on
the implied-vs-consensus gap. That reasoning was wrong: implied growth is the
growth that makes DCF value equal *spot*, so charging for growth necessarily
requires *more* growth at a fixed price. The sign that got fix C rejected is the
sign the identity predicts.

So the re-opening was correct. The answer it produced is still "do not enable" —
but for a completely different, and much better-founded, reason.

## 2. Method, and the two things that had to be true before any number counted

794 anchored inversions from `xe_iter_context` (96 symbols, **9 annual anchors**
2017-01-03 → 2025-01-02, `realized_365d` complete). Each cell's PIT context is
built **once** and solved **twice**, toggling the flag in-process, so the two arms
share a byte-identical context and fix C is the only thing in motion. All other
flags pinned at live prod values (fix A = 1, fix B = 1), `apply_fix=False`.
Read-only; nothing written to prod; zero LLM spend.

**Faithfulness — verified, not assumed.** With fix C OFF the harness reproduces
the deployed `invert_expectations` on a 24-cell stratified sample: **0/24
mismatches, `|Δ implied_5y_cagr| = 0.00e+00`, `|Δ g0| = 0`, solve method identical
on every cell.** The thing measured is the deployed kernel.

**PIT — verified, not assumed.** On the same 24 cells: the price row used for
spot is on-or-before the anchor in 24/24 (falling back to the prior trading day
when the anchor is a holiday); the newest `company_facts.filed` the extractor
could see precedes the anchor by 1–2 months in 24/24, a realistic reporting lag;
the anchor filter **excluded 147,868 fact rows** across the sample, so it is
load-bearing rather than vacuous; and the harness spot equals the panel spot
that `realized_365d` is based on to within 1e-6 in 24/24, so signal and outcome
are aligned on one base price. **0/24 violations.**

Known non-PIT elements are stated rather than hidden: `_compute_wacc` reads the
current ERP / macro panel / beta and is not anchor-aware, and cohort base rates
are fitted on full history. Both are **byte-identical across arms** (one shared
context), so they cannot manufacture a paired difference — but they mean the
absolute skill numbers are optimistic and must not be read as a tradeable IC.

> **A trap that would have produced a false null.** The obvious entry point,
> `assumption_formation.build_pit_kernel`, constructs `_Ctx` **without `s2c` or
> `maint_pct`** — both default to `None`, so the fix-C branch in `implied_price`
> can never fire through it. Measuring fix C there returns a clean, confident,
> entirely fictitious "no difference". `_invert` does pass them; the harness
> mirrors `_invert`. This is a live defect in `build_pit_kernel` in its own
> right (it also ignores fix A, reading `ebitda_margin_avg` directly instead of
> `_margin_now`), and any future flag measured through it is unmeasured.

## 3. Solver health — the decisive result

|  | OFF | ON | Δ |
|---|---|---|---|
| solved | **736** | **506** | **−230 (−31.3%)** |
| converged | 736 | 506 | — |
| `capped_at_bound` | 0 | 0 | 0 |
| `multi_driver` (newton_kkt) | 722 | 494 | −228 |
| drop: `non_fcf_invertible_fundamentals` | 33 | **262** | **+229** |
| drop: `solve_did_not_converge` | 24 | 25 | +1 |

Solved under both: **498**. Lost by enabling C: **238**. Gained: **8**. The loss
is uniform, not concentrated — per-anchor coverage loss runs 24.7% to 40.2% with
no trend. Names losing invertibility at **all nine** anchors: **ADI, ELV, MDT**;
also heavily hit are MDT, DHR, ISRG, IBM, ABT, WMT, MDLZ, CAT, INTC, SO, T, XOM,
APD, SYK, RTX, CRM.

This is pre-declared failure condition #2 of the constraints program
(`economic-constraints-program-v1.md` §6.4) in a more severe form than that
document anticipated: the constraint does not merely convert informative
multi-driver solves into one-sided bound reads, it removes them entirely. In
prod this would silently blank the implied-expectations read for a third of the
covered universe.

## 4. Why — the mechanism, and the specific defect

`implied_price` under fix C is **not monotonically increasing in `g0`. It is
hump-shaped, and eventually goes negative.** The invertibility guard
(`p(g0=0.60) > p(g0=−0.15)`) is an endpoint test that is sufficient only for the
legacy kernel, where more growth is always more value.

Measured price-vs-`g0` curves at the 2023-01-03 anchor (per share):

| `g0` | ADI OFF | ADI ON | ELV OFF | ELV ON | MSFT OFF | MSFT ON |
|---|---|---|---|---|---|---|
| −0.15 | 38.55 | 40.69 | 79.71 | 69.44 | 57.12 | 67.81 |
| 0.00 | 62.80 | **55.98** | 185.74 | **129.24** | 100.03 | 113.03 |
| 0.10 | 86.26 | 46.91 | 288.80 | 106.19 | 141.82 | 146.88 |
| 0.30 | 159.08 | 9.43 | 610.29 | −4.65 | 272.51 | 247.19 |
| 0.60 | 375.05 | **−149.98** | 1570.25 | **−534.41** | 664.13 | 519.47 |

ADI traded at **162.45** and ELV at **502.20**. Under fix C the maximum price the
kernel can produce at *any* growth rate is ~56 and ~129. Spot is unreachable —
the inversion is genuinely ill-posed, not merely mis-guarded.

Two things drive this, and the second is the larger:

1. **The charge is proportional to Δrevenue; the benefit is margin × Δrevenue.**
   Growth is accretive only where incremental ROIC ≈ `margin·(1−tax)·s2c` exceeds
   WACC. Lost cells have median `s2c` **0.696** vs **1.603** for retained cells,
   and a median incremental-ROIC proxy of **0.128** vs **0.316**.
   But only **23%** of lost cells are below WACC on that proxy — so a
   ROIC-below-WACC story explains a minority of the damage. Note ELV: `s2c` is a
   healthy 2.57, yet it fails because its margin is 6.3%. A health insurer runs
   enormous revenue on modest capital at thin margins; sales-to-capital is not a
   meaningful growth-cost conversion for it. That is the "ROIC is badly defined
   for..." failure the design doc flagged, arriving from the opposite direction.

2. **The terminal value capitalises a transitional investment burden into
   perpetuity — this is the actual bug.** `tv_gordon = last_fcf·(1+g)/(wacc−g)`
   capitalises **year-5** FCF at ~11–13×. Under fix C, year-5 FCF still carries
   the **year-5 growth** capital charge. On a high-`g0` path that charge is
   enormous (ADI at `g0`=0.60: year-5 FCF **−18.74bn** vs **+14.66bn** OFF), and
   it is then multiplied by ~11×. On ADI at `g0`=0.05 the terminal accounts for
   roughly **70%** of the OFF-vs-ON price gap. A firm growing at 2.5% in
   perpetuity should be charged `g_term / ROIC` in the terminal, not the
   reinvestment implied by its year-5 growth rate. That adjustment is standard
   and it is **absent**.

`economic-constraints-program-v1.md` §2.4 required exactly this mitigation —
*"cap the reinvestment burden so the identity cannot make growth impossible"* —
and the shipped implementation has no cap and no terminal-consistent
reinvestment. The identity is sound; the discretisation of it is not.

The anti-double-count leg works as designed, and is worth keeping: where
`maint_pct < capex_pct` (MSFT: 6.35% vs 11.70%) the ON price is *above* OFF at
low growth, which is the intended correction.

## 5. Outcome comparison, on the 498 paired cells

Effective n = **9 anchor cohorts**, not 498 rows: every name in an anchor shares
one 365-day market window. Anchors are annual, so the return windows are
contiguous and essentially non-overlapping — the overlap problem is far smaller
than the raw row count suggests, but the cross-sectional dependence is not.

Skill is sign-adjusted so positive = predicts in the economically expected
direction. 90% CIs from a 10,000-draw block bootstrap over anchor cohorts (seed
20260801); the symbol cluster bootstrap addresses the other dependence axis.

| signal | skill OFF | skill ON | **Δ (ON−OFF)** | Δ CI90 (anchor) | Δ CI90 (symbol) | sign test |
|---|---|---|---|---|---|---|
| **`value_gap` (PRIMARY)** | −0.020 | +0.002 | **+0.022** | **[−0.007, +0.052]** | [−0.008, +0.052] | +5/−4, p=1.00 |
| `demand_gap` (secondary) | −0.004 | +0.017 | +0.021 | [+0.002, +0.042] | [−0.010, +0.054] | +7/−2, p=0.18 |
| `implied_5y_cagr` (exploratory) | −0.159 | −0.113 | +0.046 | [+0.017, +0.072] | [+0.008, +0.086] | +7/−2, p=0.18 |

**Absolute skill of each arm — the question that decides whether the panel can
answer anything at all:**

| | skill | CI90 |
|---|---|---|
| `value_gap` OFF | −0.020 | [−0.086, +0.042] — **straddles 0** |
| `value_gap` ON | +0.002 | [−0.045, +0.046] — **straddles 0** |
| `demand_gap` OFF | −0.004 | [−0.066, +0.054] — **straddles 0** |
| `demand_gap` ON | +0.018 | [−0.033, +0.068] — **straddles 0** |

Neither arm predicts. Ranking two versions of a signal that has no signal is not
a question this panel can answer, and the pre-registration said so in advance.

Applying the pre-declared rule to the primary: (a) **fails** — Δ's CI straddles
0. (c) **fails badly** — 32% coverage loss. Two independent grounds for
"do not enable", plus the inconclusive route on baseline skill.

Robustness cuts, all pre-declared:
* **`fixc_active` subset only** (386 cells where the fix actually bites): Δ =
  **+0.011**, CI90 [−0.024, +0.046]. Still nothing.
* **Rank churn**: within-anchor rank correlation of `value_gap` between arms is
  **0.946** — the arms rank names ~95% identically, so a rank statistic has
  little to distinguish.
* **Kernel movement** is real, so the null is not an artefact of nothing
  happening: median Δ implied 5y CAGR **+1.44pp**, p90 **+8.66pp**, `|Δ| > 1pp`
  on **60.2%** of cells. The direction confirms the sign correction that motivated
  this re-opening.

**The paired sample is itself selected.** It is the two-thirds of names fix C does
*not* break. Pairing is what makes Δ interpretable, but Δ is conditional on the
survivors — it is not an estimate of what enabling fix C would do to prod, where
the other third would simply go dark.

## 6. One finding worth keeping, unrelated to the verdict

> **FOLLOWED UP AND RESOLVED 2026-08-01 — it is a STYLE EXPOSURE, and the
> universe selection makes it worse.** See
> [`implied-bar-ic-results.md`](implied-bar-ic-results.md) (pre-registration:
> [`implied-bar-ic-prereg.md`](implied-bar-ic-prereg.md)).
> The raw ρ reproduces exactly (+0.172 on the 736 OFF-solved cells, CI90
> [+0.058, +0.271], 8/9 anchors). Residualised against QV + momentum it falls to
> **+0.079 with a CI90 of [−0.008, +0.154]** — and the deterministic-hash **null
> floor on these same cells is +0.056**, so it beats pure noise by 0.023.
> Mechanism measured directly: the bar is ρ **−0.53** to QV and **+0.30** to
> momentum, and on this panel QV itself scored **−0.10** while momentum scored
> **+0.10**. The one negative anchor is 2022, the year the growth factor broke.
> Separately, a survivorship-free anchor-time universe attenuates the effect
> **2.7× at matched size** (+0.128 → +0.048), so the 2026-frozen panel is
> inflating it. **The "wrong sign" alarm is retired; the product caution below
> STANDS** — the bar is mostly a style score, which is a stronger reason not to
> surface it as a valuation read. Note also `value_gap`'s raw −0.079 dissolves the
> same way: the kernel's output is noise, not anti-skill.

`implied_5y_cagr` is the only quantity here with an interval that **excludes**
zero in both arms — **with the wrong sign**. Skill is `−ρ` and is negative, i.e.
**ρ ≈ +0.16**: higher implied growth predicted *higher* subsequent 365d returns
across 2017–2025.

The raw implied bar behaves as a growth/momentum exposure, not a valuation
signal. Over a period in which the growth factor ran historically hard, that is
the reading to prefer — it is factor exposure, not skill. Either way the
conclusion is the same and it is a caution for the product surface: **"implied
growth is high ⇒ the name is expensive ⇒ avoid" is not supported by this panel,
and the sign of the realised relationship is the opposite.** Fix C shrinks this
perverse loading (Δ +0.046, CI excluding 0 in both bootstraps), which is
"less anti-predictive", not "more predictive", and is not grounds for enabling it.

## 7. If fix C is revisited — what to fix first

> **ITEMS 1 AND 2 WERE IMPLEMENTED THE SAME DAY — commit `df7566d6`. FLAG STILL OFF.**
> The terminal is now charged `g_term / ROIC` through the same sales-to-capital
> conversion the explicit period uses, and reinvestment is capped at **80% of NOPAT**
> (`XE_INVERSION_REINVEST_MAX_FRAC`, the cap `economic-constraints-program-v1.md`
> §2.4 mandated and the v1 omitted).
> **Measured on ru:v2 with Phase 0 A+B live, OFF vs ON:** n **88 → 90** (was −31.3%),
> retained 87/88, lost 1 (AAL), gained 3, `capped_at_bound` 0/0, `unconverged` 0/0,
> Δ implied CAGR median **+1.61pp** with |Δ| > 1pp on 55/87.
> **LIMITATION, stated because the numbers invite over-reading:** that is **ru:v2,
> NOT** the 9-anchor `xe_iter_context` panel where the −31.3% was measured. **ADI and
> ELV are not in ru:v2 at all**, so the "previously-lost names" line says nothing
> about them — only MDT is informative. Re-running `app/evals/xe_fixc_outcome_panel.py`
> is what would confirm the repair. Recovered invertibility earns fix C the right to
> be **measured**, not to be enabled. Items 3–6 below remain open.

Not a recommendation to proceed; a note so the next attempt does not repeat this
one.

1. **Charge the terminal at `g_term / ROIC`, not at the year-5 growth rate.**
   This is the dominant term (~70% of the gap on ADI) and the clearest defect.
2. **Cap the reinvestment burden** as §2.4 required, so the identity cannot make
   growth impossible.
3. **Replace the endpoint invertibility guard** with a check near the solution,
   or solve on the monotone branch — the current guard rejects names whose
   inversion is perfectly well-posed at their actual price.
4. **Gate the charge on where sales-to-capital is meaningful.** The `[0.2, 12.0]`
   band admits ELV-type low-margin, high-turnover businesses where the conversion
   is not economic. Condition on margin as well as `s2c`.
5. **Fix `build_pit_kernel`** to pass `s2c`/`maint_pct` and use `_margin_now`,
   or every future flag measured through it is silently unmeasured.
6. **Re-measure against outcomes** — but note this panel could not resolve the
   primary even with a working kernel, so a repaired fix C needs either a wider
   panel or a different arbiter.

## 8. Artifacts

| file | what |
|---|---|
| `artifacts/fixc_outcome_arbitration_2026-08-01.json` | full pre-declared statistics, all bootstraps |
| `artifacts/fixc_outcome_panel_cells_2026-08-01.json` | per-cell record, both arms, permanently re-checkable |
| `artifacts/fixc_pit_and_faithfulness_2026-08-01.json` | the 24-cell PIT + faithfulness evidence |
| `app/evals/xe_fixc_outcome_panel.py` | the harness (shared context, two arms) |
| `scripts/xe_fixc_panel_stats.py` | the pre-declared statistics, separable from data generation |

Prod state is unchanged: `XE_INVERSION_GROWTH_REINVESTMENT` remains OFF, no env
var was set on any machine, no kernel default was modified, nothing was written
to prod.
