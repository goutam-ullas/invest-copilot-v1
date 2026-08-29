# 2.9 re-run under corrected parity: same verdict, clearer reason

**Date:** 2026-08-29 · 40 LLM calls · `kernel_id eec2bedb2fecad0d`, verified
identical to production before spending.

The first 2.9 run priced on a kernel missing all seven DCF v2 flags — a
configuration production has never run. That is a defect in the instrument, so
the gate was re-measured with the bars unchanged. **A pass would have been a
pass.**

| | first run | corrected | |
|---|---|---|---|
| BAR 1 · direction stability | 0/4 clean | **0/4 clean** | FAIL |
| BAR 2 · dispersion pre-clip | 2/4 under 0.5× | **3/4 under 0.5×** | **PASS** |
| BAR 3 · order invariance | 1/4 under 0.25× | **2/4 under 0.25×** | FAIL |

**The verdict is unchanged: FAIL, and Track A ships alone.** That is the useful
outcome — the decision did not depend on the kernel defect.

## The layer is better than the first run implied

Bar 2 now passes and bar 3 halves its failures. Under the wrong kernel the layer
looked worse than it is. It is still not a judgement source, but the gap is
narrower than reported.

| | span | SD/span | order gap | weak drivers |
|---|---|---|---|---|
| MSFT | 4.1pp | 0.678 | 0.392 | `mstar` |
| AVGO | 8.1pp | 0.472 | 0.513 | `lam`, `mstar` |
| AMZN | 19.0pp | 0.146 | 0.091 | none |
| KO | 13.2pp | 0.189 | 0.233 | `mstar` |

## The `g0` finding is now at its strongest

Majority-direction consistency, per driver (secondary metric, threshold ≥80% at
n≥5, fixed before the run):

| driver | MSFT | AVGO | AMZN | KO |
|---|---|---|---|---|
| **g0** | **100%** (n10) | **100%** (n3) | **100%** (n10) | **100%** (n2) |
| lam | 100% (n10) | 67% (n9) | 100% (n10) | 100% (n7) |
| **mstar** | 78% (n9) | 78% (n9) | 100% (n8) | **57%** (n7) |
| T | 100% (n1) | — | 88% (n8) | — |

`g0` is unanimous on every symbol, on the production kernel, across 25
assertions. Near-term revenue growth is the one quantity this layer holds a
stable view on.

`mstar` is the failure: 78%, 78%, 57% — a coin flip on KO. Consistent with the
horizon result measured separately (margin dispersion rises 2.3–5× from year 1
to year 8): the model can judge which way margin moves next year and cannot
judge where it settles.

## What I am NOT claiming

Weak drivers appear on the three narrower-span names and not on AMZN (19.0pp).
That looks like the concentration pattern — **and I am not asserting it.** The
Phase 2.1 version of exactly this claim was refuted as a kernel artifact today,
and `SD/span` is mechanically inflated by a small denominator, so the apparent
pattern may be arithmetic rather than behaviour. It needs a metric that is not
span-normalised before it means anything.

## Cost

40 calls here; 24 for the original 2.7; 60 for the prompt-depth A/B; ~30 in
probes, smoke calls and narration generation. Roughly 155 LLM calls across the
whole judgement-layer investigation, and its conclusion is that the layer does
not ship.
