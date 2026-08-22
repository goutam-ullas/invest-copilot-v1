# The suite is measured against the wrong null

**2026-08-22 · added by the driver-coverage session · code unchanged except one new
benchmark row.**

## What was missing

Every reference in the suite — `BH TQQQ` (69% vol), `BH SQQQ`, Nasdaq index 1x (23% vol) —
differs from the book (~16% vol) in **two dimensions at once**: direction *and* risk sizing.
A comparison against them cannot say which produced the result, and it credits the strategy
with a volatility reduction that vol targeting delivers on its own.

The README already concedes *"Most of the Sharpe comes from"* book-level sizing, and the
suite's own randomised-direction test says the same thing quantitatively: best rule **0.474**
against a best-of-10 noise ceiling of **0.338** — a real but modest directional edge, far
below the 0.80 headline. That result never reaches the headline table.

`benchmarks.vol_targeted_long` closes it: **same instruments, same costs, same volatility
target, no directional signal at all.**

## Result

Full sample, fixed parameters, sorted by Sharpe:

| | CAGR | Vol | Sharpe | MaxDD |
|---|---:|---:|---:|---:|
| **NULL vol-targeted long-only @15%** | 12.8% | 16.7% | **0.54** | −67.0% |
| S10 Vol-targeted trend (best rule) | 15.1% | 30.0% | 0.47 | −69.4% |
| BH TQQQ | 11.2% | 69.2% | 0.44 | −100.0% |
| BH Nasdaq index 1x | 12.6% | 23.2% | 0.44 | −82.9% |

**No individual rule beats a no-signal vol-targeted long-only.** The best is 0.47 against
0.54.

Against the walk-forward blend, which is the actual product:

| | full sample (55.5y) | real-fund era (16.5y) |
|---|---:|---:|
| suite portfolio | 0.80 | 0.97 † |
| **null: vol-targeted long-only** | **0.54** | **0.93** |
| edge | **+0.26** | **+0.04** |

† the suite's own sub-period figure.

## What this does and does not say

**Does not** invalidate the suite. Blending ten disagreeing rules and re-selecting them
walk-forward genuinely adds something: +0.26 Sharpe over the null on the full sample, and a
large drawdown reduction (−28% vs −67%) that is real and not an artifact of the benchmark.

**Does** say the edge is concentrated in the synthetic era. Real TQQQ/SQQQ data begins
2010-02-11 — **16.5 of the 45.5 headline years, about 36%**. In that window the advantage over
the null is **+0.04 Sharpe**, which is not distinguishable from nothing at this sample size.

## Suggested next steps for the suite

1. Report the null in the headline table. It is now emitted by `run.py`.
2. Re-run the walk-forward on 2010→2026 only. 23 re-optimisations over 45 years becomes ~7 over
   16 — probably underpowered, and if so *that is the finding*.
3. Widen the multiple-testing haircut. Best-of-10 understates a search of 27 params × 10 rules
   × 23 re-optimisations.
4. Report a deflated Sharpe at the true family size. This repo's own admission bar is
   `ALPHA_MIN_DSR = 0.95`, which 0 of 9 existing pods currently clear.

## On the engineering

Worth stating plainly: the audit is better than most in this repo. Seventeen checks, all
passing — lookahead tested by corrupting the future and confirming the past does not move
(max drift 0.0 across all ten rules), execution lag verified, flip costs charged twice,
simulation fidelity at correlation 0.9975/0.9983 and realised beta +2.93/−2.94. The
randomised-direction null is a genuinely good instrument. The gap is which comparison reaches
the headline, not the quality of the machinery.
