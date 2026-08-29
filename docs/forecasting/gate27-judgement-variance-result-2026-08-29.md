# Phase 2.7 gate — is the judgement layer signal or noise?

**Date:** 2026-08-29 · 4 symbols × K=6 · 24 LLM calls · `seat_inversion_reachability`
**Script:** `services/api/scripts/gate27_judgement_variance.py`
**Data:** `services/api/app/engines/frontier/artifacts/gate27-judgement-variance-2026-08-29.json`
**Bar, pre-registered before running:** SD of judged 5y CAGR **< 0.5 × frontier span**;
bull/bear framing asymmetry measured and published either way.

---

## Result on the bar as written: PASS, 0/4 failing

| | span | SD | SD/span | verdict |
|---|---|---|---|---|
| MSFT | 4.1pp | 0.01pp | 0.0024 | PASS |
| AVGO | 8.1pp | 3.99pp | 0.4919 | PASS |
| AMZN | 18.9pp | 0.69pp | 0.0364 | PASS |
| KO | 13.2pp | 1.10pp | 0.0836 | PASS |

**I do not think this is the right answer, and the fault is in the metric I
pre-registered, not in the data.**

## The metric was measured after the clip, which suppresses it by construction

The κ=0.5 arclength clip binds on nearly every run — **6/6 on MSFT, 4/6 on AVGO**.
Every clipped replicate is pinned to the cap, so their spread collapses regardless
of how far apart the underlying judgements were. MSFT's SD of 0.01pp is not
evidence the layer is consistent; it is evidence the cap bound six times out of
six.

Re-resolving the *same recorded notches* with the clip disabled (deterministic, no
additional spend) gives the layer's actual dispersion:

| | span | SD post-clip | **SD pre-clip** | **pre/span** | clip bound |
|---|---|---|---|---|---|
| MSFT | 4.1pp | 0.01pp | 1.75pp | 0.4271 | 6/6 |
| AVGO | 8.1pp | 3.99pp | **5.67pp** | **0.6990 — FAILS** | 4/6 |
| AMZN | 18.9pp | 0.69pp | 0.69pp | 0.0365 | 0/6 |
| KO | 13.2pp | 1.10pp | 1.10pp | 0.0836 | 0/6 |

On the metric that actually answers the question, **AVGO fails at 0.699** and MSFT
sits at 0.43 — close to the line rather than the 0.0024 the headline reported.

## The asymmetry is the more serious finding

Framing here is nothing but the ORDER the same evidence is listed in. The pack, the
claims, the trajectory and the reference class are identical; only the sequence
differs.

| | bull-order mean | bear-order mean | swing |
|---|---|---|---|
| AMZN | −2.84pp | −2.84pp | 0.00pp |
| KO | −1.56pp | −0.64pp | 0.92pp |
| MSFT | −5.97pp | −3.12pp | 2.85pp |
| **AVGO** | **−7.55pp** | **+1.80pp** | **9.35pp — sign flips** |

On AVGO the judgement **reverses direction** on evidence ordering alone: from
"materially less growth than the price requires" to "slightly more". AVGO is
precisely the name where this matters most — it is the off-frontier case, sitting
at its cohort's ceiling, and it is the population R3 is built to score.

This is the asymmetric persuadability recorded earlier in the programme, now
quantified on the inversion path and larger than the earlier probe suggested.

## What this does and does not license

- **It does not license shipping the judgement layer on the strength of a PASS.**
  The PASS is an artifact of measuring post-clip.
- **It does not retro-fit the bar.** The pre-registered result stands as recorded:
  0/4 failing on the metric as written. Moving a threshold after seeing the data is
  the failure the pre-registration exists to prevent, and the correct response is a
  NEW registration, not an edited one.
- **AMZN and KO look genuinely stable** — pre- and post-clip identical, clip never
  bound, KO's asymmetry under 1pp. Where the frontier is wide, the layer is
  well-behaved.
- **The problem concentrates where the frontier is narrow.** MSFT (4.1pp) and AVGO
  (8.1pp) are the two names where the clip bound and the asymmetry is large — the
  same pattern Phase 2.1 found, where authored rates missed the price-consistent
  range precisely where that range was tightest.

## Registered next, before any further run

1. **2.7b — dispersion measured PRE-CLIP.** Bar: pre-clip SD < 0.5 × span on ≥ 3 of
   4 symbols, n ≥ 10 per symbol (6 is too few to trust an SD).
2. **2.7c — order invariance.** Bar: |bull mean − bear mean| < 0.25 × span, and **no
   sign flip** on any symbol. AVGO fails this today at 1.15 × span with a reversal.
3. If 2.7c fails again, the layer is not usable as a judgement source in its current
   form: shuffle the claim order per call and average, or fix the ordering
   deterministically and treat the result as one lens rather than a view.

## Caveats

- **n = 6 per symbol.** An SD on six points is noisy; the pre/post gap is the robust
  part, the absolute SDs are not.
- Framing was operationalised as claim *ordering*, not as bull/bear *phrasing* — a
  weaker manipulation than the earlier probe, which makes the AVGO reversal more
  striking rather than less.
- One seat persona, one model. Nothing here says whether a different persona is
  steadier.
