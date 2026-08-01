# Kernel Phase 0 follow-up — the `lam` lead and the TTM margin (2026-08-01)

Handover §6 steps 2 and 3. Both were free, read-only prod measurements against the
frozen baseline. **Both came back negative.** No kernel code changed; no flag was
enabled; prod is byte-identical.

Artifacts (both reproduce the frozen baseline exactly, 86/86 to <1e-6):

| artifact | what |
|---|---|
| [`artifacts/xe_lam_prior_width_sensitivity_2026-08-01.json`](artifacts/xe_lam_prior_width_sensitivity_2026-08-01.json) | 18 prior perturbations × 86 names, plus per-driver σ·J and the raw base-rate cells |
| [`artifacts/xe_ttm_margin_derivability_2026-08-01.json`](artifacts/xe_ttm_margin_derivability_2026-08-01.json) | TTM coverage over ru:v2 + the three-way margin_start A/B |

Re-run with `scripts/diagnostics/probe_*.py` (read-only, zero LLM).

---

## 1. `lam` is NOT the mechanism — the hypothesis was backwards

The handover's lead was: `lam` may be effectively unconstrained (huge sigma) so it
absorbs the price gap freely, and a slow fade is what lets a high `g0` reprice to
spot. **Measured, that is false in both halves.**

`sigma["lam"]` is the hardcoded **0.25**, identical for all 86 names. It is not wide
relative to its peers — the cohort-derived `sigma["g0"]` has a **median of 0.424 and
a max of 0.852**. And `lam` is a *weak price lever*: the KKT step allocates deviation
∝ σ_i²·J_i, and

```
median |sigma_i * J_i|   g0 131.5   mstar 90.6   lam 10.4   T 1.0
median share of total    g0 54.1%   mstar 38.0%  lam 4.2%   T 0.4%
```

`lam` has the **smallest** |σ·J| of the three real drivers in **84 of 86** names. In
prior-SD units it moves a median of 0.043 SD (g0 moves 0.254, max 1.53).

**Direct causal test — freeze the fade entirely** (σ_lam → 1e-6, `lam` pinned at its
prior mean):

| | gap median | >10pp | >20pp | within 5pp | implied >20% | unconverged |
|---|---|---|---|---|---|---|
| base | **+3.85pp** | 21 | 6 | 41 | 20 | 0 |
| `lam` frozen at 0.25 | **+3.85pp** | 20 | 6 | 42 | 20 | 4 |

Nothing moves. On the 82 names converged in both, the gap median goes 3.58 → 3.54pp
(**−0.04pp**). PANW/AVGO/SHOP stay at 24–31pp. Freezing `lam` also *breaks* 4 solves,
because the deviation it was carrying gets pushed into `g0`, which then hits its 0.60
bound. Widening σ_lam instead makes things worse (σ=1.0 → >20pp 6→12, 11 unconverged).

**So why do the well-behaved names cluster at 0.24–0.25?** Because `lam`'s deviation
is ν·σ²·J like every other driver's, and ν scales with how far spot sits from the
prior's value. Well-behaved names have small ν, so *every* driver sits near its prior
and `lam` — the least sensitive — sits nearest. The clustering is a **thermometer for
total deviation, not a cause.** corr(lam dev, g0 dev) = −0.586.

### The one genuinely new fact about `lam`

Solved `lam` across 86 names spans **[0.072, 0.254]**. The prior mean 0.25 is an
effective **ceiling**, not a mean: 76/86 solve below it and the 10 above exceed it by
≤0.004. This is sign-structural — both regimes (need-more-value with g0 > g_term,
need-less-value with g0 driven below g_term) yield a negative ν·J_lam. Worth knowing
before anyone reads "implied fade" as a market-implied quantity: it can never come
back above prior.

`T` (ramp horizon) is a dead driver — pinning it changes nothing at all, and its
median share of absorption weight is 0.4%.

### What IS loose: the g0 prior, and why tightening it is a trap

`sigma["g0"]` is the cohort's cross-sectional SD of 1-year revenue CAGR, winsorized
only at −95%/+300% (`_CAGR_BOUNDS`) and then widened ×(1+0.35·levels) on every
fallback. Median 0.424. Consequence: PANW's implied **53%** g0 sits **0.72 SD** from
its prior mean; AVGO 0.71 SD; SHOP 0.74 SD. Only **1 of 86** names moves g0 by more
than one SD. The regularizer that is supposed to keep the answer "historically
plausible" scores the entire over-attributed tail as *inside one standard deviation
of the base rate*. It is not restraining the level because it is too wide to restrain
anything.

**And the follow-through fails, which is the point.** Substituting a robust
interquartile scale ((p75−p25)/1.349, from the quantiles already stored on the same
cells) for the outlier-inflated moment SD looks like a fix — gap median 3.85 → 1.23pp,
>20pp 6 → 3, within-5pp 41 → 62. Per the pre-registered guard, a gap collapsing toward
zero is a **failure signature**, and it is: the deviation just relocates into the
margin driver. Median implied 5y margin expansion 2.1 → 4.6pp, p90 10.5 → 20.8pp,
names implying >55% terminal EBITDA margin 3 → 6. When **both** level priors get the
same honest robust treatment, the gap median is 3.85 → 3.29pp and **>20pp gets worse,
6 → 9**.

Tightening the priors does not explain the tail. It relocates it. Do not ship this.

---

## 2. TTM margin (fix A2) — derivable, but it buys almost nothing

### It is derivable, via a bridge neither obvious construction gives you

* Quarterly rows are plentiful (521,932 for ru:v2) but the stored value is
  **YTD-cumulative** in 91 of 99 determinable names.
* **Q4 is not tagged: 1 of 103 symbols has any Q4 revenue fact.** SEC emits no
  discrete Q4 duration fact — it exists only inside the 10-K. A 4-quarter sum is
  impossible for essentially every filer, and a "4 consecutive framed quarters"
  requirement fails 86/103 for exactly this reason.
* There is **no start-date column**; a discrete 3-month fact and a YTD fact share
  symbol/concept/unit/period_end/fp/form. 14.5% of (symbol, concept, period_end, fp)
  groups hold more than one distinct value. `frame ~ '^CY[0-9]{4}Q[1-4]$'` is the
  discriminator (`CY####Q#I` = instant, NULL = usually the YTD). A naive YTD bridge
  that ignores this silently mixes 3-month and 9-month values — it produced
  TTM/FY revenue ratios of 0.48 (NKE) to 1.45 and an 88% EBITDA margin for ABBV.

The construction that works:

```
TTM = FY(latest) + Σ framed quarters after the FY close
                 − Σ matched prior-year framed quarters
```

Coverage over ru:v2 (n=103): revenue 92, operating income 94, D&A 93, **full TTM
EBITDA margin 86/103 (83%)**, 82 after gating TTM/FY revenue ratio to [0.7, 1.5]
(ABBV 0.30, SMR 0.59, MU 2.42 fail — the first-match-wins concept differs between the
FY and quarterly rows for those).

### But the effect is small, and the handover's expectation is contradicted

TTM − latest-FY margin: **median +0.09pp**, p10 −2.27, p90 +3.60. Only 7/82 differ by
>5pp, and 3 of the 4 names >10pp are pre-profit (JOBY, ENVX, RUN).

Three-way A/B on one universe (n=71, all invertible under all three; the `avg` row
reproduces the frozen baseline exactly):

| `margin_start` | gap median | gap mean | >10pp | >20pp | within 5pp | implied >20% | unconv | capped |
|---|---|---|---|---|---|---|---|---|
| 5-FY recency-weighted (pre-fix-A) | +3.84pp | +4.68 | 16 | 6 | 35 | 15 | 0 | 0 |
| latest FY (**fix A**) | +3.34pp | +3.65 | 14 | **4** | 37 | **13** | 0 | 0 |
| TTM (**fix A2**) | +3.00pp | +3.82 | 15 | **4** | 38 | **13** | 0 | 0 |

A2 adds **0.34pp** of median on top of fix A and moves the tail counts **not at all**.
45 of 71 names move under 0.5pp; 11 narrow, 15 widen.

**The handover attributes AVGO's small response to fix A to this defect. Measured,
that is not the reason.** AVGO's TTM margin is 44.2% vs 40.8% latest-FY — only
+3.4pp — and it improves the gap 27.6 → 26.4pp on a 26pp gap. Meanwhile **PANW moves
the wrong way, 24.3 → 28.2pp**, because its TTM margin (12.9%) is 4.3pp *below* its
latest FY (17.2%); A2 gives back most of what fix A won there. Same for LEU
(27.2 → 28.8) and JNJ (+4.2pp), NKE (+2.7pp), AEP (+2.2pp).

**Recommendation: do not build A2 on this evidence.** It is real, derivable and
correctly specified — and worth a third of a percentage point, with a sign that is
adverse for the very names it was proposed to fix.

---

## 3. Where this leaves the tail

Three Phase 0 fixes, the fade parameter, the prior widths and the TTM margin have now
all been measured against the tail, and none of them account for PANW at 44.5%
implied (consensus 14.7%) or AVGO at 36.4% (7.6%). The remaining live hypothesis is
the third one in handover §3 — **these prices may genuinely embed expectations no
assumption set justifies** — and it is now the *best-supported* of the three, by
elimination rather than by evidence for it.

The one thing that is now clearly documented and was not before: the inversion's
"regularized toward the cohort base-rate prior" claim is much weaker than it reads.
With σ_g0 at a 0.42 median, the prior admits the whole tail inside one SD. That is a
statement about the *base rates*, not the solver — and it means the tail is not
something the regularizer was ever going to prevent.
