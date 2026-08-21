# Result — the `g0`-only diagnosis is contradicted by the solver's own behaviour

**2026-08-21 · run under `prereg-b41-g0-attribution-observable-2026-08-21.md`, committed before
the run · pinned universe `ru:v2/xe_coverable`, n=85 · deterministic, zero LLM spend.**

## Verdict against the declared bar

| | declared | observed |
|---|---|---:|
| primary ρ(`g0_share`, log EV/EBITDA) | PASS ≥ +0.31 · FAIL ≤ 0 | **−0.309** |
| secondary ρ(`g0_share`, log P/S) | reported, not decisive | −0.205 |

**FAIL** — and not a null. The effect is real and points the **opposite way** to the prediction.

The prereg predicted `g0_share` would *rise* with the multiple, because a premium has nowhere
else to go. It *falls*.

### The control band, since a single control was not clean

The first control draw read −0.137, close enough to the observation to matter. Forty random
controls against the same multiple: **median −0.029, p5 −0.141, p95 +0.163.** The frame is
essentially unbiased and the single draw was unlucky. **The observed −0.309 sits outside the
control band.**

## The saturation hypothesis is refuted

The obvious explanation for the sign flip was that expensive names hit the `g0` bound, forcing
the solver onto other drivers. Measured: **`capped_at_bound` is 0 of 85.** No name is at the
bound. Saturation is not the mechanism.

## What is actually happening

| tercile by EV/EBITDA | n | mean `g0_share` | mean \|z_g0\| |
|---|---:|---:|---:|
| cheapest | 28 | **0.555** | 0.30 |
| middle | 28 | 0.421 | 0.15 |
| richest | 29 | **0.376** | 0.28 |

`g0_share` falls monotonically with the multiple, but **absolute `g0` displacement does not**
— it is ~0.30 at the cheap end and ~0.28 at the rich end. What changes is the *other* drivers:
richer names displace `lam`, `mstar` and `T` **more**, so `g0`'s share of total displacement
falls while its own displacement holds.

**Expensive names are not being forced into `g0`. They move the other three drivers harder.**

## The diagnosis that has underpinned B.4.1 is wrong as stated

The premise throughout — in the prereg, in the af sector-confound work, in four channel designs
— has been *"the kernel can place a valuation premium only in revenue `g0`."* The solver's own
output contradicts it. The premium is distributed across all four drivers, and more so for the
names carrying the most premium.

### Reconciling that with the evidence that the fixes worked

`#1` (buyback) and `#2` (exit multiple) demonstrably reduced implied growth — AAPL 23.5%→17.0%,
NVDA 32.6%→21.4% — and cut between-sector variance 59%. That is not in doubt.

The reconciliation is structural, and it is the useful part:

- `#1` and `#2` added value channels **outside the four-driver vector** — a share-count drift
  and a terminal-multiple blend. They absorb premium that the four drivers otherwise had to
  carry *collectively*.
- `#3`, `#2b`, fix C and fix D all **retuned parameters within the existing structure** —
  a WACC leg, an exit-multiple premium, a reinvestment charge, a prior SD. They redistribute
  premium among the four rather than giving it somewhere new to go.

So the constraint is not "everything lands in `g0`". It is that **the four drivers collectively
cannot absorb the premium correctly, and only channels added outside them help.** That is a
sharper statement, it fits every result in this workstream, and it predicts which future
channels are worth building.

## Standing

- The **af sector-confound finding is unaffected.** It was measured as an orthogonal IC with a
  random control and bootstrap CIs on a different cohort by a different instrument, and
  independently reproduced. It shows the af edge aligns with the kernel's sector partition; it
  never depended on the `g0`-only mechanism being the cause.
- **Criterion (b) stays retired.**
- **No fifth channel should retune the four drivers.** On this evidence that class is exhausted:
  four attempts, four failures, and now a mechanism that explains why.

## Honest limits

One anchor date, one universe, n=85. `g0_share` uses absolute z-displacement, so it measures
*how far* each driver moved from its prior, not how much *value* each move contributed — two
drivers can move equally and matter unequally. A value-weighted attribution would be the
stronger instrument and is the natural successor if this line is continued. ρ = −0.309 sits
essentially at the 80%-power MDE (0.306) declared in advance, so the effect is detected, not
comfortably resolved.
