# Result — the rules subtract value on every pair; the risk dial is vol targeting

**2026-08-22 · run under `PREREG-multi-instrument-search.md`, committed before the run ·
real fund data only, no synthetic pre-inception series.**

## Verdict against the declared bar: FAIL

The prereg declared PASS as "beats its pair's null by more than the noise ceiling AND the 0.25
paired MDE". Nothing came close — the best rule **lost** to the null on all three pairs, so the
noise ceiling was never reached for.

Fixed parameters, each strategy against **its own pair's** vol-targeted-long null:

| pair | years | null Sharpe | best-of-10 rules | edge |
|---|---:|---:|---:|---:|
| SP500_3x (SPXL/SPXS) | 17.7 | **0.72** | 0.45 | **−0.27** |
| R2000_3x (TNA/TZA) | 17.7 | **0.38** | 0.33 | **−0.05** |
| SEMIS_3x (SOXL/SOXS) | 16.4 | **0.82** | 0.55 | **−0.27** |

**On real fund data, ten EOD long/short rules subtract 0.05–0.27 Sharpe versus doing nothing
but sizing a long position to a volatility target.**

NDX_3x (TQQQ/SQQQ) is absent: the warehouse holds only 483 rows for that pair. It is the one
instrument the suite was built and tuned on, and it is the one not independently testable here.
That is worth stating plainly rather than filed as a footnote.

## What the risk dial actually is

Sweeping the vol target on the null, common window 2010-03 → 2026-08 (16.4y):

| pair | 10% | 15% | 20% | 30% | 50% |
|---|---:|---:|---:|---:|---:|
| **SEMIS_3x** CAGR | 10.4% | 14.6% | 18.6% | 25.7% | **35.1%** |
| max DD | −14.3% | −21.0% | −27.7% | −40.5% | −61.0% |
| Sharpe | 0.82 | 0.82 | 0.82 | 0.82 | 0.81 |
| **SP500_3x** CAGR | 9.1% | 12.5% | 15.7% | 22.2% | 27.9% |
| max DD | −15.0% | −22.1% | −27.5% | −36.7% | −54.2% |
| Sharpe | 0.69 | 0.69 | 0.70 | 0.76 | 0.78 |
| **R2000_3x** CAGR | 4.6% | 5.7% | 6.4% | 7.2% | 9.8% |
| max DD | −18.1% | −27.6% | −37.3% | −52.3% | −73.5% |
| Sharpe | 0.33 | 0.33 | 0.33 | 0.33 | 0.41 |

**Sharpe is flat across the dial.** Return and drawdown scale together, roughly
proportionally. That is what a risk dial should do, and it means there is no free lunch in the
setting — you choose a risk level and receive proportional return, nothing more.

So the honest answer to "maximise returns at different risk levels" is: **the vol target is the
dial, and it is approximately Sharpe-neutral. Everything interesting is instrument selection.**

## Instrument choice dominates strategy choice

The Sharpe spread across pairs is **0.38 → 0.82**, a gap of 0.44. The spread from adding a
directional strategy is **−0.27 to −0.05**. Choosing the instrument is worth several times more
than choosing the rule, and in the opposite direction.

Split-half stability of each null (mid 2018-05):

| pair | H1 | H2 | stable |
|---|---:|---:|---|
| SEMIS_3x | 0.83 | 0.85 | **yes** |
| SP500_3x | 0.81 | 0.59 | yes |
| R2000_3x | 0.51 | 0.12 | **NO** |

Semis is the most stable and the highest — but **its entire window is the semiconductor
supercycle**, and a split-half within one secular trend cannot detect that the trend was the
cause. Do not read 0.82 as a forward expectation. R2000 is unstable and its second half is
close to zero, which is the honest reading of a pair whose underlying went nowhere.

## Naive diversification hurts here

Equal-weight across all three at 15%: **Sharpe 0.67, CAGR 11.1%, max DD −20.9%** — worse than
SEMIS alone (0.82) because it averages in R2000 at 0.33. Blending only helps when the members
are individually worth holding.

## What this does not establish

The search was declared underpowered before it ran: paired MDE@80% is 0.25 Sharpe and the
effect on offer is ~0.04. **A negative result at this power is not proof the rules are
worthless** — it is consistent with a small positive edge the design cannot see. What it does
rule out is an edge large enough to matter, on these instruments, in this window.

These are also fixed-parameter runs, not walk-forward. The suite's headline uses walk-forward
selection, which added +0.20 over the null on its own instrument. This test says that
machinery does not transfer to other pairs with fixed parameters; it does not test whether
walk-forward selection would.

## What would actually be worth testing next

1. **Walk-forward on the three new pairs**, matching the suite's harness. That is the fair
   comparison and it is the one piece of machinery that demonstrably added value.
2. **Acquire TQQQ/SQQQ deep history into the warehouse** so the suite's own instrument is
   testable outside its own cache.
3. **Stop searching for directional rules on this data.** Three pairs, 17 years, ten rules, all
   negative, in a design that could not have detected the effect anyway. The next dollar is
   better spent on instrument coverage than on more rules.
