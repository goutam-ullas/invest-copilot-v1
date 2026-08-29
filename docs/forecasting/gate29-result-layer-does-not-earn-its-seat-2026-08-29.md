# Phase 2.9 gate — FAIL on all three bars. Track A ships alone.

**Date:** 2026-08-29 · 4 symbols × K=10 · 40 LLM calls · rebuilt §2.2a contract
**Measured PRE-CLIP** (κ disabled, asserted at process start) — decided before the
run, because 2.7's post-clip measurement produced a false pass.
**Script:** `services/api/scripts/gate29_direction_stability.py`
**Data:** `app/engines/frontier/artifacts/gate29-direction-stability-2026-08-29.json`

| | span | SD pre-clip | SD/span | order gap | contested | abstain | sign flips |
|---|---|---|---|---|---|---|---|
| MSFT | 4.1pp | 2.83pp | 0.691 | 0.302 | 20% | 0% | `mstar` |
| AVGO | 8.1pp | 4.22pp | 0.521 | **0.903** | **70%** | 0% | `lam`, `mstar` |
| AMZN | 18.9pp | 1.29pp | 0.068 | 0.052 | 20% | 0% | `T` |
| KO | 13.2pp | 2.98pp | 0.226 | 0.251 | 0% | 20% | `mstar` |

| bar | required | result | |
|---|---|---|---|
| 1 · direction stability | no sign flip, any symbol | 0/4 clean | **FAIL** |
| 2 · dispersion pre-clip | < 0.5 × span on ≥3 of 4 | 2/4 | **FAIL** |
| 3 · order invariance | < 0.25 × span on all | 1/4 | **FAIL** |

## The decision, per the rule registered before the run

> *"If direction stability fails again, the layer is not a judgement source: ship
> Track A alone, which §3.3 already names as an acceptable outcome and which
> Phases 0–1 have already made shippable."*

**Direction stability failed again. Track A ships alone.** The deterministic
expectations read — the inversion, the frontier, the required path, the base-rate
percentiles, the segment decomposition, the falsifiers — is the product. The LLM
judgement layer does not earn a seat on this evidence.

That is not a disappointing outcome. It is the outcome the whole apparatus was
built to be able to reach, and Phases 0–1 already shipped the part that works: the
required-path block is live in production briefings today.

## The rebuild helped, and not enough

Sign-flipping drivers, old harness → rebuilt:

| | old | new |
|---|---|---|
| AVGO | **4/4** `T g0 lam mstar` | 2/4 `lam mstar` |
| KO | 2/4 `T mstar` | 1/4 `mstar` |
| MSFT | 1/4 `lam` | 1/4 `mstar` |
| AMZN | 0/4 | 1/4 `T` |

Seven flipping drivers became five. The worst case halved. Asking for direction
instead of magnitude was the right change and it was not sufficient.

## What the failure is actually made of

**`mstar` is the problem — it flips on 3 of 4 symbols.** Terminal EBITDA margin
five-plus years out may simply not be judgeable from filing evidence: nothing in a
10-K speaks to it directly, so the model is extrapolating rather than reading.
`lam` and `T` flip once each; `g0` — near-term growth, where the evidence is most
direct — **never flips on any symbol**.

**AVGO contests 70% of the time, and that is the layer working correctly.** In 7 of
10 responses it asserted a driver in both directions in the same reply, and the
sizing refused to resolve it. That is the model saying the evidence is two-sided —
which for a business at its cohort's growth ceiling is very likely true. Under the
old harness the same ambiguity appeared as sign flips across replicates; now it is
stated once, explicitly, in a single response. The instrument improved even though
the verdict did not.

**AMZN's flip is immaterial and bar 1 cannot see that.** `T` flips, but the
displacement range is −3.61pp to −0.14pp and SD/span is 0.068. A sign flip on a
driver that barely moves the answer is not the same failure as one that reverses
the verdict, and the bar as written treats them identically. That is a real
weakness in bar 1 — recorded here as a defect in the metric, **not** used to argue
a pass.

## Hypotheses for a future registration — not conclusions

Recorded so they are pre-registered rather than discovered after the fact:

1. **Restrict the layer to `g0`.** It never flipped on any symbol across 40 calls.
   Near-term growth is where filing evidence actually speaks. A layer that asserts
   only on `g0` might pass all three bars — untested, and slicing to it now would
   be exactly the post-hoc fitting the pre-registration exists to prevent.
2. **Weight bar 1 by impact.** "No sign flip on a driver whose displacement exceeds
   X% of span" separates AMZN's inconsequential `T` flip from AVGO's `mstar`.
3. **Treat the contested rate as an output, not a diagnostic.** "The evidence on
   this name is two-sided" is a publishable finding, and it is one the model
   produced reliably.

## Caveats

- One seat persona, one model, four symbols, K=10. This says the layer as built
  does not clear these bars; it does not say no layer could.
- Framing was operationalised as claim ordering, a weaker manipulation than
  phrasing — which makes AVGO's 0.90 × span order gap more striking, not less.
- Costs: 40 calls for 2.9, 24 for 2.7, 3 in probes and smoke.
