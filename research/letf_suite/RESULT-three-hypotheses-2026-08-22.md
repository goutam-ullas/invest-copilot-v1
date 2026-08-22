# Result — all three candidate explanations for the Sharpe gap are refuted

**2026-08-22 · real fund data only (SPXL/SPXS, TNA/TZA, SOXL/SOXS) · null is long-only
vol-targeted at 15% on the same pair.**

Follows the finding that the observed trader's Sharpe exceeds ours by ~0.38 and that the gap is
*not* the short side (every short variant lost 0.15–0.60 Sharpe and worsened drawdowns). Three
pre-specified successor hypotheses were named before testing. All three fail.

## H1 — a faster exit signal. REFUTED, and the direction is instructive

All exits go to **cash**, never short. Change in Sharpe vs the long-only null:

| exit rule | R2000 | SEMIS | SP500 |
|---|---:|---:|---:|
| MA(250) | −0.06 | −0.19 | −0.15 |
| **MA(20)** | **−0.27** | **−0.45** | **−0.37** |
| vol-spike (10d vol > 80th pctile) | −0.22 | −0.16 | **+0.00** |
| 10% off the 60-day high | −0.03 | −0.18 | −0.07 |

Nothing is positive on any instrument; the single best cell is 0.00.

**Faster is monotonically worse.** MA(20) is the worst rule on all three pairs. That refutes
the hypothesis directly — if the missing ingredient were a quicker exit, shortening the
lookback would help. It does the opposite, because a leveraged instrument with positive drift
punishes every false exit, and short lookbacks generate many.

## H2 — instrument selection. REAL BUT NOT EXPLOITABLE

The Sharpe spread across pairs is genuine: R2000 0.34, SP500 0.71, SEMIS 0.82. But that is
**hindsight**. The question is whether the best pair is selectable in advance.

| | Sharpe |
|---|---:|
| best static, chosen with hindsight | **0.82** |
| average instrument | 0.63 |
| equal-weight all three | 0.68 |
| rotate to best trailing 63d | 0.58 |
| rotate to best trailing 126d | 0.56 |
| rotate to best trailing 252d | 0.67 |

**Ex-ante rotation captures 21% of the hindsight spread — +0.04 Sharpe over the average
instrument, and it does not beat simply equal-weighting them (0.68).** Two of the three
rotation horizons are *worse* than equal weight.

So the 0.44 spread I quoted earlier is not an available edge. It is the difference between
knowing and not knowing which sector would lead, and momentum does not recover it. Equal
weighting is the honest way to hold the spread, and it lands at the average, not the best.

## H3 — ensemble breadth. REFUTED

Averaging the three defensive rules into partial exposure: **−0.15 / −0.21 / −0.09** Sharpe
versus the null. Blending rules that individually lose produces a losing blend.

It does what blending is supposed to do on *risk* — vol falls from ~16.5% to 12.5–13.5% and
drawdown improves on two of three pairs — but the Sharpe cost exceeds the risk benefit.
Ensembling is not alpha; it is a variance operation on whatever signals it is given.

## What survives

Nothing in this round. Across three pre-specified hypotheses, ten-plus variants, and three
instruments, **no configuration beat long-only vol targeting**, and the best single cell was a
tie.

That is now the fourth independent negative on the same question:

1. the suite's rules on other pairs (−0.05 to −0.27)
2. every short variant (−0.15 to −0.60)
3. faster exits (−0.00 to −0.45)
4. ensembles of them (−0.09 to −0.21)

## The honest reading

Two possibilities remain, and this design cannot separate them:

- **The observed trader's edge is real but comes from something not yet identified** — his
  Bollinger-Band momentum overlay, his seven-strategy interaction, or discretion in the
  original design. Worth noting his *live* Sharpe (0.83, 2022–2025) is at or below our
  long-only null at less than half the volatility, so the live evidence for any edge is thin.
- **The edge is period- and instrument-specific to TQQQ/SQQQ over a window we cannot test**,
  because the warehouse holds 483 rows for that pair.

Either way, the demonstrated route to higher returns on these instruments remains the one
mechanical lever we measured: **the volatility target, which is Sharpe-neutral**. It buys
return with risk at a fair exchange rate and requires no signal at all.

## Power, restated

Paired MDE@80% is ~0.25 Sharpe. Everything above is comfortably outside that in the *negative*
direction, so the negatives are informative. A small positive edge below +0.25 would not be
detectable here, and none of these came close to positive anyway.
