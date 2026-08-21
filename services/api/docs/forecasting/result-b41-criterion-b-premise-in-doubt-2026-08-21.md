# Result — the bar's sector structure is inherited from PRICE, and criterion (b)'s premise is now in doubt

**2026-08-21 · pinned universe `ru:v2/xe_coverable`, n=88 · deterministic, zero LLM spend.**
**Supersedes the "inflated 2.60×" reading in
`result-b41-is-the-sector-structure-real-2026-08-21.md`.**

## What was missed

That document compared the implied bar's between-sector share against *fundamentals only* —
trailing revenue CAGR and ROIC — and concluded the bar was 2.60× over-concentrated by sector.

The inversion has **two** inputs, not one. It divides a **price** by a **fundamental**. Price
was never decomposed. Doing so inverts the conclusion.

## Result

| series | between-sector share |
|---|---:|
| log P/S multiple (the *price* input) | **0.194** |
| **implied bar (the output)** | **0.143** |
| trailing revenue CAGR (the *fundamental* input) | 0.055 |
| ROIC | 0.087 |

Rank correlation of the implied bar against each input, same names:

| against | ρ |
|---|---:|
| log P/S multiple | **+0.673** |
| trailing revenue CAGR | +0.357 |

**The bar tracks the valuation multiple roughly twice as strongly as it tracks growth, and its
between-sector share sits BETWEEN its two inputs** — below price (0.194), above fundamentals
(0.055).

That is what a faithful inversion should look like. The implied bar is *what the price
requires*; a sector trading cheaply requires less growth to justify itself however fast it
actually grew. The "scrambled" ordering flagged in the previous document is largely explained:
Consumer Cyclical grew 24.5% but trades at 2.62× sales, so it requires a low bar; Energy grew
4.0% at 2.15× sales, so it requires more than its growth suggests.

## Why this puts criterion (b) in doubt

Criterion (b) requires between-sector variance to **fall**. On this evidence a substantial part
of that variance is **inherited from price**, which the kernel must respect — it is the thing
being inverted, not an error being introduced.

Driving the bar's between-sector share down from 0.143 moves it *away* from the 0.194 carried
by the prices it inverts, and toward the 0.055 of the fundamentals. A channel that succeeds on
criterion (b) as written would be making the bar reflect **price less faithfully**.

That reframes all four failures. `#2b`, `#3`, fix C and fix D may not have failed because they
were badly aimed. They may have failed because **the criterion asks for something a correct
inversion should not do.**

## Stated as a question, because it is not settled

The original defect is real and independently evidenced: the kernel can place a premium only
in revenue `g0`, and the af signal's edge was shown to align with the kernel's own sector
partition rather than economic sector — a finding that stands on its own measurement, not on
criterion (b).

What is now uncertain is whether **between-sector variance of the implied bar** is the right
*observable* for that defect. Two readings fit the evidence:

1. **The structure is inherited and fine.** The bar sits between its inputs; there is nothing
   to remove; criterion (b) is mis-specified and should be replaced.
2. **The structure is inherited AND distorted.** Price legitimately drives sector structure,
   but the g0-only channel translates a price premium into implied growth at a *sector-varying
   rate*, so the residual after accounting for the multiple is the artifact.

Reading 2 is testable and is the natural next measurement: **regress the implied bar on the
multiple, and decompose the RESIDUAL by sector.** If the residual has no between-sector
structure, reading 1 holds and criterion (b) should be retired. If it does, that residual —
not raw between-sector variance — is the correct target, and every channel so far has been
scored against the wrong statistic.

## Recommendation

**Stop building channels.** Four have been built and measured against criterion (b); a fifth
scored against a possibly mis-specified statistic would cost real work and settle nothing. Run
the residual decomposition first. It is free, deterministic, uses the pinned universe and the
committed harness, and it either retires the criterion or replaces it with a defensible one.

## Limits

One anchor date, one universe, n=88. P/S is a crude multiple — it ignores capital structure
and margin, which matters most for Energy and Utilities. A margin-aware multiple (EV/EBITDA)
would be a better price proxy and should be used in the residual test. None of this touches
gate (a), which remains deferred with its floor.
