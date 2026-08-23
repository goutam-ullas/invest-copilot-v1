# Prereg — the per-name `g0`-attribution observable, replacing criterion (b)

**Declared 2026-08-21, before the observable is measured. Power computed first.**
Replaces criterion (b), retired in `result-b41-criterion-b-retired-2026-08-21.md` because its
statistic could not be distinguished from its own permutation null (0.141 observed, null p95
0.181, p=0.161) at n=85 with 9 sectors.

## The defect being observed

`expectations_inversion` solves for four drivers — `g0`, `lam` (fade), `mstar` (terminal
margin), `T` (fade horizon) — under a regularised objective. Share count is fixed, terminal
margin is priored on the current margin, and there is no discount-rate channel. A company whose
price carries a premium therefore has almost nowhere to put it except revenue growth `g0`.

That is a **per-name** property. Criterion (b) tried to observe it through a **cross-sectional
sector aggregate**, which has k=9 effective units and no power.

## The observable

For each name, with `mu`/`sigma` the driver priors from `_driver_priors` and `d*` the solved
drivers:

```
z_d       = (d_solved − mu_d) / sigma_d        for d in {g0, lam, mstar, T}
g0_share  = |z_g0| / Σ_d |z_d|
```

`g0_share` is the fraction of total prior-normalised driver displacement that lands in revenue
growth. It is bounded [0, 1], defined per name, and needs no sector grouping. **n = 85 effective
units, not 9.**

## The prediction, stated before measurement

If the bottleneck is real, a name whose price carries more premium must push `g0` harder
relative to the other drivers. So:

> **`g0_share` rises with the valuation multiple.**

Primary test: Spearman ρ between `g0_share` and `log(EV/EBITDA)`, over the pinned universe
`ru:v2/xe_coverable` (sha `20375c1a…`), `apply_fix=True`, channels `#1+#2` as in production.

## Power, computed BEFORE the bar

n=85, SE(ρ) ≈ 1/√(n−1) = 0.109.

| | |ρ| |
|---|---:|
| detectable at p<0.05 two-sided | 0.214 |
| **MDE at 80% power** | **0.306** |
| MDE at 90% power | 0.354 |

Simulation, 2000 draws: power 0.43 at true ρ=0.20, **0.77 at ρ=0.31**, 0.95 at ρ=0.40.

## The bar

> **PASS: ρ ≥ 0.31, one-sided (the direction is predicted).**
> **FAIL: ρ ≤ 0.** The premium is not preferentially routed to `g0`; the bottleneck as
> described is not visible per name and the diagnosis needs rethinking.
> **UNRESOLVED-UNDERPOWERED: 0 < ρ < 0.31.** A true effect in this band is detected less than
> ~77% of the time, so a miss here is not evidence of absence.

The middle band is declared *because* the power calculation says it exists. Criterion (b) had no
such band, which is how four channels came to be scored on noise.

## Controls declared in advance

- **A random control driver.** Substituting a uniform random value for `g0_share` must produce
  ρ within the null. Reported alongside, always.
- **`n` is reported.** Names that fail to invert are excluded and counted; a result must not
  improve by shedding names.
- **The multiple is `log(EV/EBITDA)`**, named now, not chosen after seeing both. P/S is reported
  as a secondary only, and disagreement between them is reported rather than resolved by
  picking.

## What this does not test

Not gate (a), which stays deferred with its floor. Not whether any channel fixes the defect —
this establishes whether the defect is *observable per name* at all. If it is not, no channel
can be scored against it and the workstream should stop rather than build a fifth.
