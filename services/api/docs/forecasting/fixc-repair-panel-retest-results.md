# Repaired fix C, re-tested on the 9-anchor panel — RESULTS

Plan step 1 of the 2026-08-02 DO list
([`lead-analyst-remediation-plan-v1.md`](lead-analyst-remediation-plan-v1.md)).
Same harness (`app/evals/xe_fixc_outcome_panel.py`), same pre-registration
([`fixc-outcome-arbitration-prereg.md`](fixc-outcome-arbitration-prereg.md)),
same analysis script (`scripts/xe_fixc_panel_stats.py`) — none of the three was
edited for this run. The only thing that changed is the code under test:
`df7566d6` repaired fix C's terminal charge and added the reinvestment cap.

Zero LLM spend. Read-only; nothing written to prod. Flag remains **OFF**.

---

## VERDICT

**The repair is CONFIRMED. The enable decision is INCONCLUSIVE. Leave
`XE_INVERSION_GROWTH_REINVESTMENT` OFF.**

Two separate findings, and conflating them is the mistake to avoid:

1. **Solver health — the repair works, and this is what the re-test was for.**
   Invertibility loss falls from **−31.3%** to **−2.0%** (736 → 721 solved).
   ADI, ELV and MDT — which lost **all nine** anchors under v1 — now lose
   **1, 0 and 0** respectively. The residual loss is diffuse (max 3 anchors for
   any one name) rather than structural. Pre-declared condition (c) is met.

2. **Skill — the panel still cannot arbitrate the identity.** On the raw signal
   the pre-declared rule now passes on every clause, Δ = **+0.041** with a CI90
   of [+0.016, +0.068]. That reading does not survive contact with evidence that
   post-dates the pre-registration: residualised against QV + momentum — the rung
   the implied-bar audit established as primary for this exact signal — Δ falls
   **71% to +0.012, CI90 [−0.018, +0.042], straddling zero**, and **both arms sit
   at zero skill** (OFF −0.011, ON +0.000). That fires the pre-registration's own
   second inconclusive route verbatim: *a panel with no baseline signal has no
   power to rank two versions of it.*

So: fix C has earned the right to be measured. It has not earned a prod flag.
That is the same conclusion as 2026-08-01 and it is reached for a completely
different reason — the previous "do not enable" rested on a broken solver, which
is now fixed.

---

## 1. Controls — what makes this run comparable to the last one

**The OFF arm reproduces the 2026-08-01 run bit-for-bit.** All 736 solved cells
return an identical `implied_5y_cagr` (max |Δ| = **0.00e+00**), identical
ok-status on 794/794, identical solve method. The repair touches only code gated
behind the flag, and that is measured rather than asserted. Everything that
differs between the two studies is fix C's implementation.

**Faithfulness re-verified.** With the flag OFF the harness reproduces the
deployed `invert_expectations` on the 24-cell stratified sample: 0/24 ok-status
mismatches, `|Δ implied_5y_cagr| = 0.00e+00`, solve method identical on all.

**PIT re-verified.** Spot row on-or-before the anchor in 24/24; newest visible
`company_facts.filed` precedes the anchor in 24/24; the anchor filter excluded
**147,868** fact rows across the sample, so it is load-bearing; harness spot
equals the panel spot behind `realized_365d` in 24/24.

> A checking artefact worth recording, because it is the same shape as the
> `period_end`-is-TEXT gotcha in the handover: a first pass reported "13 spot
> rows after the anchor". They were not. `spot_row_date` is a timestamp string,
> so `'2017-01-03 00:00:00+00:00' > '2017-01-03'` compares TRUE
> lexicographically. Comparing the date part gives 0/24. The leak was in my
> comparison, not in the data.

**Environment pinned to the previous run.** The harness's flag snapshot is
byte-identical to the 2026-08-01 dump: fix A = 1, fix B = 1, buyback = 1,
exit-multiple = 1, quality channels = 0, `apply_fix=False`,
`XE_INVERSION_REINVEST_MAX_FRAC` at its code default 0.80 (unset on Fly).

---

## 2. Solver health — the decisive result, and it is decisive the other way now

| | OFF | ON (v1) | ON (repaired) |
|---|---|---|---|
| solved | 736 | 506 (**−31.3%**) | **721 (−2.0%)** |
| converged | 736 | 506 | 721 |
| `capped_at_bound` | 0 | 0 | **0** |
| `multi_driver` (newton_kkt) | 722 | 494 | **699 (−3.2%)** |
| drop: `non_fcf_invertible_fundamentals` | 33 | 262 | **38** |
| drop: `solve_did_not_converge` | 24 | 25 | **34** |
| cells lost by enabling C | — | 238 | **25** |
| cells gained by enabling C | — | 8 | **10** |

Per-anchor coverage loss, which under v1 ran 24.7%–40.2% with no trend:

| anchor | OFF | ON | Δ |
|---|---|---|---|
| 2017-01-03 | 71 | 68 | −4.2% |
| 2018-01-02 | 77 | 76 | −1.3% |
| 2019-01-02 | 79 | 77 | −2.5% |
| 2020-01-02 | 85 | 85 | **0.0%** |
| 2021-01-04 | 82 | 81 | −1.2% |
| 2022-01-03 | 82 | 78 | −4.9% |
| 2023-01-03 | 89 | 89 | **0.0%** |
| 2024-01-02 | 86 | 84 | −2.3% |
| 2025-01-02 | 85 | 83 | −2.4% |

**The three names the repair was aimed at.** ADI 9/9 → **8/9** (loses only
2019-01-02), ELV 9/9 → **9/9**, MDT 9/9 → **9/9**. The commit message for
`df7566d6` was explicit that its ru:v2 validation said nothing about ADI or ELV
because neither is in ru:v2. This run is the evidence that was missing, and it
confirms the repair on exactly those names.

The 25 remaining losses are spread over 19 symbols and all 9 anchors, worst-hit
ISRG and APP at 3 each. They lean high-growth / high-margin — NVDA, APP, ISRG,
CRM, NOW, AMD, MU — which is where a growth-capital charge bites hardest, so the
residual is the identity working, not the guard failing. `capped_at_bound` stays
0/0 in both arms.

The pre-declared threshold was "no material rise under ON in drop-outs,
`capped_at_bound`, or loss of `multi_driver` solves". At −2.0% coverage and
−3.2% multi-driver, condition (c) is met.

---

## 3. Skill — the pre-declared statistic, reported as declared

Paired cells (solve under BOTH arms, with `realized_365d` and a reference
growth): **711** across 9 anchors and 94 symbols, of which 599 are
`fixc_active`. Under v1 the paired set was 498 — **so the two studies' skill
numbers are not directly comparable**: v1's pairing excluded the third of the
panel fix C broke, and that exclusion is itself selection. The repaired run's
paired set is 711 of 736, i.e. nearly the whole panel.

| signal | skill OFF | skill ON | Δ | Δ CI90 (anchor block) | sign test |
|---|---|---|---|---|---|
| `value_gap` (**primary**) | −0.078 | −0.037 | **+0.041** | [+0.016, +0.068] | 7+/2−, p 0.18 |
| `demand_gap` (secondary) | −0.070 | −0.023 | +0.047 | [+0.024, +0.072] | 7+/2−, p 0.18 |
| `implied_5y_cagr` (exploratory) | −0.165 | −0.093 | +0.072 | [+0.032, +0.112] | 6+/3− |

Symbol cluster bootstrap agrees on the primary: [+0.015, +0.068].
`fixc_active`-only subset (599 cells): Δ = **+0.049**, CI90 [+0.017, +0.082].

Kernel movement is real, so nothing here is an artefact of the arms coinciding:
median Δ implied 5y CAGR **+2.06pp**, p90 +9.48pp, `|Δ| > 1pp` on **66.4%** of
cells. Within-anchor rank correlation between arms is 0.934 (v1: 0.946) — high,
but the pre-declared "barely moves the ordering" route is not triggered.

**Read literally, the pre-declared rule now says ENABLE:** (a) Δ > 0 with a CI
excluding 0 ✓, (b) secondary moves the same way ✓, (c) solver health met ✓,
(d) paired restriction plus the `fixc_active` cross-check ✓. §4 is why that
reading should not be acted on.

---

## 4. POST-HOC — the raw Δ is mostly a style effect

**Not pre-registered. Labelled post-hoc and reported as such.** It exists because
of a measurement that did not exist when the pre-registration was written: the
implied-bar audit ([`implied-bar-ic-results.md`](implied-bar-ic-results.md),
`7d388b6e`, committed hours later) established that on these same cells the raw
signal is largely a **style exposure**, and that `value_gap`'s raw −0.079
"dissolves under residualisation".

That is exactly the number this study's OFF arm reports (−0.0779) — an
independent reimplementation landing on the audit's figure, which is a useful
cross-check on both.

Script: `scripts/xe_fixc_residualised_delta.py`. It borrows the residualisation
ladder from `xe_implied_bar_ic.py` and the pairing/bootstrap conventions from
`xe_fixc_panel_stats.py`; it invents no statistic.

| rung | controls | skill OFF | skill ON | Δ | Δ CI90 |
|---|---|---|---|---|---|
| C0 | none (raw) | −0.078 | −0.037 | **+0.041** | [+0.016, +0.068] |
| C1 | QV | −0.044 | −0.013 | +0.031 | [+0.007, +0.055] |
| **C2** | **QV + momentum** | **−0.011** | **+0.000** | **+0.012** | **[−0.018, +0.042]** |
| C3 | + size, sector | −0.034 | −0.029 | +0.006 | [−0.011, +0.023] |

C0 reproduces `xe_fixc_panel_stats.py`'s +0.0411 to four decimals from a
separate code path.

**Placebo passes.** The deterministic-hash null is identical in both arms, so a
correct procedure must return exactly Δ = 0. It returns **0.0 at every rung** —
the machinery does not manufacture a difference out of noise.

Two things follow:

* The improvement is **71% smaller** once QV and momentum are controlled, and
  its interval then straddles zero at both C2 and C3.
* At C2 **both arms are at zero**: OFF −0.011, ON +0.000. The pre-registration's
  second inconclusive route is written for exactly this — *"if the baseline
  signal does not predict returns at all, the panel has no power to rank two
  versions of it, and no amount of Δ arithmetic fixes that."*

**What this does not say.** It does not show the raw Δ is fake arithmetic — the
raw numbers are correct. It shows the quantity they are computed on is mostly a
factor loading, so "fix C improves it" is not the same claim as "fix C makes the
kernel more predictive". The style-loading measurements are mixed on mechanism:
`value_gap`'s correlation to QV is +0.296 OFF → +0.315 ON, to momentum −0.156 →
−0.121. Fix C does not simply strip a style exposure; it moves the signal within
a space where the style is doing most of the work.

**Honesty note on process.** A post-hoc analysis that reverses a pre-declared
PASS is precisely the move pre-registration exists to prevent, so it should not
pass unremarked. The defence is that the residualised rung is not a metric chosen
after seeing this result — it is the primary rung of a *separate* study that was
pre-registered and published before this run existed, on the same 736 cells,
about the same signal. The alternative was to enable a prod flag on a statistic
another committed document already showed to be a style score.

---

## 5. What is now settled and what is not

**Settled.** Fix C's v1 defects were real and are fixed. The identity no longer
makes the price function hump-shaped, the cap holds, and invertibility is back
within 2% of baseline including on the three names that lost every anchor. The
`df7566d6` commit message's stated limitation — "measured on ru:v2, not on the
9-anchor panel; ADI and ELV are not in ru:v2 at all" — is now discharged.

**Not settled, and not settleable here.** Whether charging for growth makes the
kernel more accurate. Effective n = 9 anchor cohorts, and the baseline signal has
no measurable skill once style is controlled. This is the third pre-registered
study to return "inconclusive on outcomes" on this panel for the same structural
reason, and it will not be the panel that resolves it.

**Recommendation.** Leave the flag OFF. Not because fix C is wrong — the
reinvestment identity remains a sound correction to a real defect, and growth
being nearly free in the objective is still a structural flaw — but because the
only evidence that would justify flipping it is outcome skill, and this
instrument cannot measure it. If fix C is to be enabled, the honest justification
is *"the identity is right"*, argued on economics, and taken as a modelling
decision with its 2pp coverage cost stated — not as a measured improvement.

---

## Artifacts

| file | contents |
|---|---|
| `artifacts/fixc_repair_panel_cells_2026-08-02.json` | 794 per-cell records, both arms, repaired fix C. Pairs with `fixc_outcome_panel_cells_2026-08-01.json` (v1); the OFF arms are bit-identical |
| `artifacts/fixc_repair_panel_stats_2026-08-02.json` | the pre-declared statistics, unmodified script |
| `artifacts/fixc_repair_residualised_delta_2026-08-02.json` | the post-hoc ladder, placebo and style loadings |
