# The implied bar's +0.16 is a STYLE EXPOSURE, amplified by universe selection — RESULTS

Pre-registration: [`implied-bar-ic-prereg.md`](implied-bar-ic-prereg.md), committed
in `db2a70ae` and pushed to `origin/main` **before** any orthogonalised statistic
was computed. Nothing below deviates from it. The decision rule was applied
mechanically (`xe_implied_bar_ic.verdict`), not chosen after the fact.

---

## VERDICT — pre-declared outcome (a): STYLE EXPOSURE

**The expectations-inversion premise is NOT refuted. But it is not vindicated
either — and the honest reading of that distinction is the whole result.**

The raw finding reproduces exactly and is robust *as a raw statement*:
`implied_5y_cagr` predicts forward 365d returns at pooled ρ **+0.172**, CI90
**[+0.058, +0.271]** excluding zero, positive in **8 of 9** anchors.

It does not survive the repo's standard control set. Residualised against
QV + momentum it falls to **+0.079**, its CI90 **[−0.008, +0.154]** includes zero,
and it is positive in only **6 of 9** anchors.

**The decisive comparison is not against zero.** The deterministic-hash null
control, scored through the identical pipeline on these same cells, prints
**+0.056** (CI90 [+0.030, +0.084]). The orthogonalised implied bar beats pure
noise by **+0.023** — comfortably inside the null's own spread. Adding size and
sector (C3) takes it to **+0.039**, *below* the C2 null floor.

> **A signal that clears zero by 0.079 and clears the measured null by 0.023 is
> not a signal.**

**Two independent boring explanations are supported; the alarming one is not.**

---

## 1. The pre-declared ladder — primary sample, 736 cells, 9 anchors, 96 symbols

Pooled Spearman of the per-anchor-z, residualised signal vs `realized_365d`
(`assumption_formation._orth_ic`'s form). Control coverage: 727/736 QV, 736/736
momentum.

| signal | C0 raw | C1 QV | **C2 QV+mom** | C3 +size+sector | anchors +ve (C2) |
|---|---|---|---|---|---|
| **`implied_5y_cagr`** | **+0.1716** | +0.1652 | **+0.0786** | +0.0386 | 6/9 |
| `value_gap` (the kernel's output) | −0.0793 | −0.0479 | −0.0184 | −0.0449 | 4/9 |
| `demand_gap` | +0.0804 | +0.0696 | +0.0478 | +0.0379 | 6/9 |
| **`null` (deterministic hash)** | **+0.0450** | +0.0366 | **+0.0564** | +0.0245 | 7/9 |

Read the last row first. Every C2 point estimate in this table is within one null
floor of the null floor.

## 2. Uncertainty — effective n = 9, and it matters

10,000-draw block bootstrap, whole cohorts, seed 20260801 (matching the fix-C study).

| signal / rung | anchor-block CI90 | frac > 0 | sign test |
|---|---|---|---|
| `implied_5y_cagr` C0 | **[+0.058, +0.271]** — excludes 0 | 0.991 | 8/9, p = **0.039** |
| `implied_5y_cagr` **C2** | **[−0.008, +0.154]** — includes 0 | 0.935 | 6/9, p = 0.508 |
| `value_gap` C0 | [−0.132, −0.031] — excludes 0, **wrong sign for a value gap** | 0.001 | 2/9, p = 0.180 |
| `value_gap` C2 | [−0.080, +0.048] — includes 0 | 0.320 | 4/9, p = 1.00 |
| `null` C2 | [+0.030, +0.084] | 1.000 | 7/9, p = 0.180 |

The symbol-cluster bootstrap gives `implied_5y_cagr` C2 = [+0.033, +0.121],
excluding zero — but that treats the 9 shared 365-day market windows as
independent, which is the wrong dependence axis for this question and was
pre-declared as secondary. Even taken at face value it puts the signal at +0.077
against a null of +0.057.

**Disclosed: the primary threshold was cleared by 0.0014.** Rule (a) required
C2 < 0.08; the measured value is 0.0786. That margin alone would be a coin-flip
between (a) and (c). The reading is secure not because of the threshold but
because the C2 estimate fails to clear the measured null, C3 falls below it, the
paired-498 cut is weaker still (C2 +0.066, C3 −0.002), and the mechanism in §3 is
measured directly.

## 3. The mechanism, measured rather than inferred

The implied bar is very substantially a repackaged style score:

| | Spearman vs `implied_5y_cagr` (per-anchor z, pooled) |
|---|---|
| QV (value+quality) | **−0.533** |
| 12-1 momentum | **+0.301** |

And over this panel and period those styles paid in exactly the direction that
produces the finding:

| control | own raw IC on this panel |
|---|---|
| QV | **−0.0998** (value/quality LOST in mega-caps, 2017–2025) |
| momentum | **+0.1047** |

A high implied bar *is* "expensive, with momentum". Being expensive with momentum
paid over 2017–2025 in mega-caps. That is the finding, and it is a factor loading.

## 4. Regime split — not uniform, and the exceptions are the right ones

Per-anchor IC of `implied_5y_cagr`:

| anchor | n | C0 raw | C1 QV | C2 QV+mom | C3 | null (C2) |
|---|---|---|---|---|---|---|
| 2017-01-03 | 71 | +0.272 | +0.259 | +0.210 | +0.177 | −0.003 |
| 2018-01-02 | 77 | +0.141 | +0.113 | +0.105 | +0.023 | +0.132 |
| 2019-01-02 | 79 | +0.171 | +0.257 | +0.222 | +0.141 | +0.054 |
| 2020-01-02 | 85 | +0.300 | +0.291 | +0.179 | +0.124 | +0.033 |
| 2021-01-04 | 82 | +0.124 | +0.170 | +0.082 | −0.025 | +0.004 |
| **2022-01-03** | 82 | **−0.321** | −0.274 | −0.220 | −0.097 | −0.013 |
| 2023-01-03 | 89 | +0.411 | +0.338 | +0.190 | +0.153 | +0.145 |
| 2024-01-02 | 86 | +0.314 | +0.267 | **−0.069** | −0.056 | +0.103 |
| 2025-01-02 | 85 | +0.086 | −0.009 | **−0.105** | −0.168 | +0.018 |

The single negative raw anchor is **2022** — the rate-shock year in which the
growth factor was destroyed. That is precisely the signature of a growth
exposure, and it was pre-declared as such ("sign concentrated in the growth-led
years ⇒ a style reading"). Momentum absorbs 2024 and 2025 outright, flipping both
from clearly positive to negative.

## 5. T7 — the survivorship probe, and it is NOT a small effect

The panel's 96 symbols are a **2026-frozen mega-cap universe back-run to 2017**
(`ru:v2`/`mu:v1` lineage, derived 2026-07-30). A name whose 2017 bar was high and
which then disappointed fell out of the 2026 list and was never sampled.

The proxy passes its pre-declared faithfulness gate comfortably: median per-anchor
ρ(`bar_proxy`, `implied_5y_cagr`) = **0.585** vs a required 0.30.

Same proxy, same horizon, same price source — **only eligibility differs**:

| universe | mean IC | anchors +ve |
|---|---|---|
| **panel 96 (2026-frozen)** | **+0.1275** | 8/9 |
| survivorship-free top-96 (size-matched) | **+0.0479** | 5/9 |
| survivorship-free top-150 | +0.0451 | 6/9 |
| survivorship-free top-200 | +0.0504 | 6/9 |
| survivorship-free top-300 | +0.0286 | 6/9 |
| survivorship-free top-500 | +0.0114 | 6/9 |

**A 2.7× attenuation at matched size**, so this is selection and not a size effect
— the survivorship-free arms sit in a tight +0.011…+0.050 band across a 5× range
of universe breadth, while the frozen panel sits at +0.128.

The survivorship-free arm is genuinely near-complete: of the top-500 names with an
anchor price, only **0.5%–2.5%** lack a price at anchor+365, so the delisting
channel is closed. (The larger 500 → ~390 attrition is `sharadar_sep` coverage at
the anchor date, determined entirely by pre-anchor data, so it is PIT-safe.)

**Pre-declared condition (d) did NOT formally fire** and is not claimed. It
required the survivorship-free IC to be **≤ 0**; at matched size it is +0.048. T7
therefore *corroborates* rather than decides. Reported as measured, not as
re-cut after the fact.

## 6. The contrast that matters for the product

The pre-registration declared in advance: *the raw bar being a growth proxy would
be unsurprising; the serious result would be the GAP being backwards.*

**The gap is not backwards. The gap is nothing.** `value_gap` — the kernel's
actual output — comes in at C2 **−0.018**, CI90 [−0.080, +0.048], straddling zero,
4/9 anchors positive, and inside the null band. Its raw C0 of −0.079 (CI excluding
zero, i.e. "the kernel called cheap and cheap earned less") **also dissolves under
residualisation**, so that apparent anti-skill was a style artifact too.

This extends rather than contradicts the fix-C study, which found `value_gap`
skill straddling zero on the paired 498. On the full 736 the raw number looked
mildly anti-predictive; residualised, it is noise.

## 7. Findings worth keeping beyond this question

* **The null floor is PANEL-SPECIFIC and its sign flips.** The repo's recorded
  floor is **−0.067** (2024–25, 19-anchor cohort). On these cells the same
  deterministic-hash control prints **+0.045 raw / +0.056 orthogonalised**, CI90
  [+0.030, +0.084]. Anyone quoting −0.067 as "the" floor here would be using a
  floor of the **wrong sign**, and would score a pure-noise signal as a +0.12 beat.
  Re-measure the floor on the cells in hand; do not import it.
* **QV was NEGATIVE on this panel (−0.0998).** The deterministic value/quality
  spine that carries the equity seats does not work on a 96-name mega-cap
  universe over 2017–2025. Any seat validated on this panel inherits that.
* **The `numpy`+Accelerate matmul warnings are spurious here — verified, not
  assumed.** They fire from inside numpy's own `pinv`/`lstsq` internals; 0 of
  2,944 residual values are non-finite, and `lstsq` vs `pinv` agree to
  **7.6e-15**. (Matches the recorded gotcha; checked rather than trusted.)

## 8. What this does and does not license

**Does:** retire the alarm. "Higher implied growth predicted higher returns,
therefore the valuation logic is backwards" is **not supported**. The relationship
is a growth/momentum loading measured over a growth-led decade, inflated further
by a survivorship-selected universe.

**Does not:** vindicate the inversion premise. The kernel's output has no
measurable skill on this panel in either direction. This study removes a reason to
tear the premise down; it supplies no reason to trust it.

**And the product caveat from the fix-C study STANDS, unchanged.** Whatever the
cause, the raw implied bar is not a valuation signal a user should act on.
"Implied growth is high ⇒ expensive ⇒ avoid" is not supported by this panel — and
now we know the reason is that the bar is mostly a style score, which is if
anything a stronger argument against surfacing it as a valuation read.

**The panel still cannot resolve much.** Effective n = 9. The pre-registration
said so in advance and the sign test confirms it: 6/9 gives p = 0.51. What is
established is the *direction* of the attenuation — raw +0.17 → +0.08 → +0.04
against a +0.06 null, with a measured mechanism (ρ = −0.53 to QV, +0.30 to
momentum) and a measured 2.7× selection effect. Three independent lines, all
pointing the same way.

## 9. Artifacts

| file | what |
|---|---|
| `artifacts/xe_implied_bar_ic_2026-08-01.json` | every statistic, all bootstraps, per-anchor detail, T7 sweep, numerics check |
| `app/evals/xe_implied_bar_ic.py` | the harness — `collect` (prod, read-only) / `analyze` (pure, no DB) |
| `implied-bar-ic-prereg.md` | the pre-registration, committed first |
| `artifacts/fixc_outcome_panel_cells_2026-08-01.json` | the signal + outcome source, unmodified |

Signal and outcome were read **verbatim** from the committed fix-C per-cell
artifact — the kernel was never re-run, so this audit could not perturb the
quantity it audits, and every number is recomputable from two committed files plus
the collected controls.

Prod state unchanged: read-only, nothing written, no env var set on any machine,
no kernel default modified, **zero LLM spend**.
