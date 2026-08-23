# Result — the bar's sector structure is inflated ~2.6×, and criterion (b) needs a target

**2026-08-21 · pinned universe `ru:v2/xe_coverable`, n=88 · deterministic, zero LLM spend.**

Run after four channels failed criterion (b), to test the thing all four failures had in
common: that every channel moves the *level* of the implied bar and none moves its *sector
structure*. The question behind that: **is the sector structure an artifact at all?**

Criterion (b) requires between-sector variance to FALL. That is only correct if the structure
is spurious. Sectors do genuinely differ in growth, so a "correct" bar should retain *some*
between-sector variance — and a criterion that pushes it toward zero would be removing signal.

## Method

Decompose the implied bar the same way as criterion (b), then decompose two **measured**
fundamentals over the identical names and sectors as external anchors. The anchors are inputs
the kernel inverts *against*, not outputs it produces, so they are not circular.

Shares are the comparison, not levels: the implied bar and a growth rate are on different
scales, and a share is scale-free.

## Result

| series | n | between (×10⁻⁴) | within (×10⁻⁴) | **between share** |
|---|---:|---:|---:|---:|
| **implied bar** | 88 | 16.92 | 100.99 | **0.143** |
| trailing revenue CAGR (measured) | 88 | 31.24 | 534.39 | **0.055** |
| ROIC (measured) | 83 | 47.42 | 494.64 | **0.087** |

**The implied bar concentrates 2.60× more of its variance between sectors than the trailing
growth it inverts against** (14.3% vs 5.5%), and 1.6× more than ROIC (8.7%).

So criterion (b)'s premise **holds**: the bar's sector structure is inflated relative to what
the underlying fundamentals justify. The four failures were not because the target is
imaginary.

But the structure is **not** purely artifact either. The fundamentals themselves carry 5.5–8.7%
between-sector share. A bar driven to zero between-sector variance would be *further* from the
fundamentals than it is now, in the opposite direction.

## The gap this exposes in criterion (b)

As written the criterion is asymmetric:

| | as written | problem |
|---|---|---|
| between-sector | must **fall** | **no target** — "fall" is satisfied by falling to zero |
| within-sector | must be **preserved** | floored |

The floor stops a channel destroying within-sector information. Nothing stops one destroying
*between*-sector information, and on this evidence between-sector variance is roughly 40% real
(5.5/14.3) rather than 0% real.

**Proposed amendment — give between-sector a target, not just a direction:**

> The implied bar's **between-sector share** should move from **0.143** toward the measured
> fundamental band of **0.055–0.087**, and is not required to go below it. A channel that
> drives the share below ~0.055 is removing genuine sector structure and fails on the same
> logic as the within-sector floor.

This makes criterion (b) symmetric — a target and a floor on each component — and it converts
"between must fall" from an unbounded direction into a falsifiable interval.

## What this says about Fix D, restated

Fix D moved between 16.92 → 12.87 and within 100.99 → 77.83, leaving the **share at 0.142 —
unchanged from 0.143**. Under the amended criterion it made *no progress at all*: it scaled
both components down together. That is the same verdict the within-floor already gave, reached
independently, which is a useful check on both.

## An observation worth following, not yet a finding

The bar's sector ordering does not track trailing growth:

| sector | implied | trailing |
|---|---:|---:|
| Consumer Cyclical | 9.6 | **24.5** |
| Communication Services | 7.5 | **19.9** |
| Industrials | 10.4 | 16.1 |
| Technology | 18.5 | 20.8 |
| Energy | **9.5** | 4.0 |

The bar is not uniformly above or below trailing growth — the relationship is scrambled.
Consumer Cyclical and Communication Services grew fastest and carry among the lowest implied
bars; Energy is the reverse. That is not what a pure level inflation looks like, and it is
where a fifth channel should be aimed if one is written.

## Honest limits

One anchor date, one universe, n=88. Trailing growth and ROIC are backward-looking, so a bar
that legitimately anticipates a *change* in sector fortunes would read as inflated here — the
2.60× is an upper bound on the artifact, not a point estimate of it. A consensus-forward anchor
was attempted first and discarded: the derivation from `consensus_estimates` produced
implausible levels (0.2% for Technology), so it is not reported as evidence.
