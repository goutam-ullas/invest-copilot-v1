# 2.7 root cause: the harness asks the model for the one thing it cannot do

**Date:** 2026-08-29 · follows `gate27-judgement-variance-result-2026-08-29.md`
**No additional LLM spend** — every figure below is drawn from the 24 calls already
made, or from free inspection of the evidence pack.

My first diagnosis was "claim ordering flips the sign, so shuffle and average."
That is a fix for the symptom, and a bad one: shuffling would produce a *stable*
number without producing a *real* one, laundering noise into apparent consensus.
The instability has four identifiable causes and none of them is ordering.

---

## The finding that reframes it

Sign flips across replicates of **identical evidence**, per driver:

| symbol | g0 | lam | mstar | T | drivers flipping |
|---|---|---|---|---|---|
| AMZN | `1,2,1,2,1,1` | `-1,-2,-1,-2,-1,-1` | `2,3,2,3,2,2` | `-1×6` | **0 of 4** |
| MSFT | `-3,-3,-3,-2,-2,-3` | `-2,-2,-2,1,1,-2` | `2,2,2,1,1,1` | `1×5` | 1 of 4 |
| KO | `-4×6` | `2,2,2,1,2,2` | `1,1,1,-1,1,1` | `-1,-1,-1,1,-1` | 2 of 4 |
| **AVGO** | `2,2,2,-2,2,-2` | `-2,-2,-2,2,-2,-1` | `4,4,4,-2,-2,-1` | `-2,-1,-2,1,1,1` | **4 of 4** |

AVGO reverses on **every driver**. That is not a view expressed with noise; it is
the absence of a view.

And the pattern across symbols is the tell. **KO's `g0` is −4 in all six
replicates** — rock solid. The model knows a soft-drinks company does not compound
at 22.9%; that requires no analysis, only general knowledge. AVGO asks whether a
semiconductor business can sustain a 45.7% year-one ramp, which requires reasoning
from the evidence — and there the output collapses.

**The model is stable exactly where the harness is not needed, and unstable exactly
where it is.**

---

## Four causes, in order of severity

### 1. Evidence is tiered by provenance, not by relevance

`claim_typer` assigns tier A — cap ±4 notches, a **full sigma** — by source
reliability. So these license a maximum-strength judgement about five-year growth
durability:

```
cap±4   Segment Gaming is 4.2% of revenue
cap±4   Segment Windows is 3.1% of revenue
cap±4   Segment Linked In Corporation is 3.2% of revenue
```

They are true, audited, and completely uninformative about the question asked.
Measured across the four symbols, claims that say anything forward-looking about
growth or margin durability:

| | claims | forward-looking | share |
|---|---|---|---|
| MSFT | 38 | 9 | 24% |
| AVGO | 44 | 10 | 23% |
| AMZN | 46 | 7 | 15% |
| KO | 45 | 10 | 22% |

**Three quarters of the pack does not bear on the question.** With that ratio,
whichever informative claim happens to be salient dominates — which is precisely
why ordering moves the answer. Ordering is the mechanism; irrelevance is the cause.

The tier system conflates *is this true?* with *does this bear on the question?*
Those are different, and only the second should license a notch.

### 2. The model never sees what its notch does

The seat proposes in units of 0.25σ and receives no feedback — not during the call,
not across calls. It cannot know whether `g0: −3` moves the required CAGR by 0.1pp
or 5pp, because nothing tells it. It is being asked to calibrate in a unit it has
never observed the effect of.

### 3. That unit has a dead zone the model cannot see

Measured in 2.4: on MSFT, `g0` notches of **−2, −3, −4 and −6 all resolve to the
same point** (17.976%). The price constraint absorbs everything past roughly half a
sigma. So a large part of the magnitude space is inert, the model's `−3` vs `−4`
distinction is unobservable to it *and* has no effect, and any variance we measure
in that range is pure noise being solicited by the harness.

### 4. The coordinate system is not one anyone reasons in

`g0`, `lam`, `mstar`, `T` are kernel parameters. `lam` is a fade rate whose sign is
counter-intuitive — a *higher* lambda means growth decays *faster*, so a durable
franchise takes a *lower* one. It is the driver that flips on MSFT, and it is the
driver whose mapping from the MC vocabulary inverts sign (§2.4c).

Nobody forms a view about lambda. They form a view about whether Azure keeps
growing at 30%.

---

## The fix is a pattern this codebase already proved

`submit_narrative_sensitivity` states the principle in its own docstring:

> *You supply the judgement — which drivers matter, how they work, and which input
> carries them. The engine supplies the magnitude.*

That layer works. The 2026-08-28 verification run produced **40/40 drivers with an
agent-supplied `maps_to`**, spread across all five model inputs with no collapse,
and every magnitude measured by shocking the input through the DCF rather than
asserted. Its history is instructive too: `magnitude_dollar` used to be required,
the agent invented it, and five of eight drivers came back carrying the same figure
because it tracked the share price rather than the business. The fix then was to
stop asking for magnitude.

**The inversion seat re-introduces exactly the defect that was removed.** It asks
the model for a calibrated magnitude in an unfamiliar unit, against evidence
selected for provenance, with no feedback, in a range that is partly inert.

### What the redesign looks like

1. **Ask for identity, direction and mechanism — never magnitude.** "Growth
   durability here rests on the AI ASIC ramp, which is customer-concentrated
   [claim_id]" is a judgement a language model is good at. "−3 notches on g0" is
   not.
2. **Let the engine size it.** The move comes from measured base rates conditional
   on the cited mechanism, the same way the tornado measures a driver's magnitude
   instead of asking for it.
3. **Gate evidence by relevance to the question**, and set the cap from
   informativeness rather than source reliability. A segment-share descriptor
   should license nothing.
4. **Ask in business coordinates** — a view about the path, or about a segment —
   and let the engine invert that into `g0`/`lam`/`mstar`/`T`. The decomposition
   already exists for names whose segments reconcile.
5. Only after 1–4 does ensembling mean anything. Averaging over shuffles before
   then produces a stable number with no content.

---

## Status of the gate

2.7 is not "failed on ordering, retry with shuffling". It is **the wrong harness**,
and 2.7b/2.7c as registered would measure the wrong thing more precisely. They
should be superseded rather than run: the object to gate is a judgement layer that
supplies mechanism, not magnitude.

The pre-registered 2.7 result stands as recorded and is not edited.
