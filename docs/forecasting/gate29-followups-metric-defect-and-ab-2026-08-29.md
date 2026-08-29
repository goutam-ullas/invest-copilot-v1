# 2.9 follow-ups: the horizon holds, and bar 1 was a bad metric

**Date:** 2026-08-29 · 60 LLM calls (A/B) + free re-analysis of the 2.9 run
Follows `gate29-result-layer-does-not-earn-its-seat-2026-08-29.md`.

Two open items were tested. Both returned, and one of them found a defect in the
gate's own instrumentation.

---

## 1. The evidence horizon — confirmed, after I measured the wrong thing first

First pass measured **growth** dispersion by year across replicates and found it
flat or falling (AVGO 0.51×, KO 0.23× from y1 to y8). That reads as a refutation
and is not one: growth's late years are pinned by a terminal growth rate fixed in
the projection context, so they cannot disperse whatever the model says.

`mstar` is the **margin**. Measured there:

| | y1 | y3 | y5 | y8 | y8/y1 |
|---|---|---|---|---|---|
| MSFT | 1.80pp | 5.39pp | 8.98pp | 9.00pp | **5.01×** |
| AVGO | 1.34pp | 4.03pp | 6.72pp | 6.74pp | **5.01×** |
| KO | 0.87pp | 2.62pp | 4.37pp | 4.38pp | **5.00×** |
| AMZN | 1.16pp | 2.28pp | 2.21pp | 2.66pp | 2.30× |

Replicates agree on next year's margin to ~1pp and disagree on the terminal margin
by 4–9pp. AMZN — the one symbol where `mstar` never flipped — has both the lowest
ratio and the lowest absolute spread, which is the hypothesis predicting itself.

**The claim is not "`mstar` is unjudgeable". It is that the model can judge which
way margin moves next year and cannot judge where margin settles.** Same quantity,
different horizon, opposite reliability.

## 2. The prompt-depth confound — INCONCLUSIVE, and the script's verdict is wrong

`lam` had a two-line description; `mstar` had one. The A/B equalised them on the
three symbols where `mstar` flipped. The script printed *"prompt depth does NOT
explain it"*. That conclusion is not supported, for a reason visible in its own
output: **the thin arm failed to reproduce its own baseline.**

| symbol | `mstar` in gate 2.9 | thin arm | rich arm |
|---|---|---|---|
| MSFT | 8 assertions, flip | 10, flip | 8, flip |
| AVGO | 6 assertions, flip | **3, no flip** | 3, no flip |
| KO | 7 assertions, flip | **5, no flip** | 5, no flip |

AVGO's negative rate in 2.9 was 1 in 6. Drawing only 3 assertions gives
`(5/6)³ = 58%` chance of missing it — the thin arm was **more likely than not** to
miss the very thing it was the control for. On two of three symbols both arms sat
at 100% consistency and had no room to move.

On the one symbol with room, the rich description **helped**:

| | thin | rich | |
|---|---|---|---|
| MSFT | 70% | **88%** | +18pp majority-direction consistency |

So the caveat is not dismissed. Prompt depth plausibly matters; this test could not
measure it at n=1 informative symbol.

## 3. Bar 1 of the gate is sample-size dependent

Binary flip asks *"did ANY assertion carry the opposite sign"*, which is
monotonically more likely the more often a driver is asserted. Measured on the 2.9
data: AVGO's `g0` drew 3 assertions and "passed"; AVGO's `lam` drew 10 and "failed".
**The metric partly ranks assertion frequency rather than stability.**

Majority-direction consistency is not fragile that way, and re-reading 2.9 with it
gives a far cleaner ranking:

| driver | MSFT | AVGO | AMZN | KO |
|---|---|---|---|---|
| **g0** | 100% | 100% | 100% | 100% |
| **lam** | 100% | 70% | 100% | 100% |
| **mstar** | 62% | 83% | **100%** | 57% |
| T | — | — | 78% | — |

`g0` is unanimous on every symbol. `lam` is unanimous on three of four. `mstar` is a
near coin-flip on MSFT (62%) and KO (57%).

**This does not overturn the recorded FAIL.** Bars 2 and 3 — pre-clip dispersion
(2/4, needed ≥3) and order invariance (1/4, needed 4/4) — are not sample-size
fragile and both failed on their own. The verdict stands; only the reasoning behind
bar 1 is retired.

## Registered for any future attempt

1. Replace binary flip with **majority-direction consistency**, bar stated in
   advance, plus a **minimum assertion count per driver** — below it, report
   "insufficient" rather than "stable".
2. Re-run the prompt-depth A/B only on symbols with headroom (consistency < 90% in
   the control), which is the only place it can measure anything.
3. Equalise the description depth of **all four** drivers before any further
   stability claim, since the confound is now shown to be plausibly real.

## Cost note

The A/B was 60 calls, not the 30 I quoted before running it — three symbols times
two arms times K=10. My estimate omitted the second arm.
