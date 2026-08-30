# Dawo analytical core — target architecture and migration

**Version:** v1.4
**Date:** 2026-08-30
**Status:** design. Phase 2.1 has returned (§7). Build proceeds; the measurements
that need calendar time are pre-registered and sealed forward, not waited on.

## Revision note — v1.3 → v1.4

**U5 is closed: the terminal-margin band is cohort-relative.** `_MSTAR_LO/_MSTAR_HI`
and `_BOUNDS["mstar"]` were a global `(0.02, 0.60)` while the growth leg was scored
against a per-company reference class. §1 says the deterministic layer is
"cohort priors, percentiles, `cohort_snapshot_id`"; one leg of it was a pair of
literals. Both now read `margin_delta` at 5y — the prior `feasibility.assess`
already used, and the same construction `_driver_priors` already used for
`mstar_mu` — anchored on today's margin: `band = margin_now + [p5, p95]`.

The anchoring is what carries the semis-vs-retailer distinction, not the cohort
key. WMT's band is (2.0%, 23.2%) and APP's is (56.1%, 95.0%) off the *same* kind
of cell, because the CHANGE is the cohort's statement and the LEVEL is the
company's own.

Measured on ru:v2, flag off vs on
(`services/api/docs/forecasting/artifacts/xe_cohort_margin_band_2026-08-30.json`):

| | off | on |
|---|---|---|
| invertible | 90/122 | 90/122 |
| frontier | 83/122 | **88/122** |
| median span | 16.71pp | 15.34pp |
| span <2pp | 1 | 0 |

No name lost invertibility and no name lost a frontier. Five gained one — AAL,
APP, APTV, CTSH, RGLD — the NVDA defect, which was never one symbol.

**The old ceiling was saturating, and the check that said otherwise was looking
at a different driver.** §0 carries "MEASURED 2026-07-31 (n=86): `capped_at_bound`
was False for 20 of 20 names checked, so no channel is saturated". That flag
reads `g0`. On `mstar`, APP and RGLD were pinned at exactly 60.00% — both ~79%
margin businesses — and the solve put the difference into revenue growth: 20.9%
and 34.0% implied, falling to 13.5% and 26.6% once the bound stopped binding.
That is the over-attribution §0 attributes to relative prior tightness, arriving
by a second route nobody was watching.

**The published range moved for 82 of 83 names, and the direction is the
finding.** 51 narrowed, 31 widened. The old grid ran −5..+20pp — an *upward*
ladder — while the measured 5y margin-change distribution is roughly symmetric
(global cell n=2,424: p5 −23.9pp, p95 +28.1pp). So the old frontier asked what
growth WMT needs at a 40% terminal margin, and published the answer (−7.3%) as
the bottom of its range; and it never asked what MSFT needs if margins compress,
so its range topped out at 18.4%. Both are now bounded by the reference class:
WMT 6.4–21.5%, MSFT 14.4–33.5%.

**Two things this deliberately does NOT do.** The band is p5..p95 but the
frontier grid is p10..p90: a band is a box the solve may not leave and being
generous costs nothing, while a grid point becomes a published endpoint, and on
the cells these names resolve to (n≈31–92) p5 is about two observations. And an
out-of-band grid point is CLAMPED to the band edge and relabelled with the
percentile it actually sits at, never dropped — dropping is what the global
ceiling did to NVDA, and doing it at the floor instead is the same one-sidedness
wearing the other sign (WMT's p10 and p25 both land under the absolute floor).

**Stated limitation.** For three names — APP, OXY, RGLD — the band's upper edge
is the absolute 95% guard, not a measurement: a very high margin today plus a
fat-tailed sector cell puts `margin_now + p95` past it. OXY's p90 grid point is
an 88.2% terminal margin, which is a cyclical swing read as a steady state. The
point is labelled p90 and the band records `basis`, `cohort_level` and `n`, so
the claim is legible; it is not yet corrected.

`kernel_config` gains `mstar_band` (the policy, not the per-symbol band) so a
cohort-banded row and a globally-banded row cannot share a `kernel_id`. That
moves every `card_id`, which drops the narration cache — measured 6/8 serving
before, 0/8 after, 7/8 once regenerated (TSM abstains by design).

## Revision note — v1.2 → v1.3

**The Lead Analyst was run, and its authored growth rate was published as our
position on the frontier. That is the failure §1 of this document describes, in
the words it uses to describe it**, and it went unnoticed because the surface it
fed rendered perfectly.

The run: `run_lead_analyst_batch --symbols=AVGO` (2026-08-29, $4.61). It authored
`growth_cagr` 0.17 / 0.08 / 0.26 for base/bear/bull; `assumption_ledger` read the
base against the frontier and recorded `off_frontier`, 10.27pp outside, 1.26x the
span; the route served it and the UI led with "we don't think this price is
reachable."

Every step worked. The input was meaningless:

- The 17% fed a DCF **the same run discarded** — its method list ends
  `dcf_excluded_unreliable`. The published targets came from forward P/E and
  segment sum-of-parts. So the growth rate never priced anything in the run's own
  output, and reading it as "our view of the business" reads a rejected input.
- §1 predicted exactly this: *"a free-authored growth rate has no guaranteed
  relationship to the price being valued... a separate DCF that happens to run on
  the same ticker. That is precisely why the two tracks do not meet."*

What changes:

**1. The off-frontier position is the USER's, not ours.** With 2.9 failed and
Track A shipping alone, the LLM may not emit a growth rate and the seat that
would have displaced the prior did not earn its seat — so **there is no sanctioned
source for an "our view" number at all**. v1.2 left `off_frontier` sourced from
the authored scenario bundle, which is the one remaining path by which the
retired pipeline re-enters. The gap surface stays; its input becomes the number
the user authors in "Your View" (`SymbolPage.yourView`, already wired through
`IdeaLab` and `ValuationTab` via `onYourViewChange`).

This is strictly better than a repair. It makes the Brief purely a function of
the price — the moment a number appears that is not, it is the user's and it sits
in their section — and it turns the disagreement into the ACC capture prompt
§2.4a already argued for: *"the price needs 34.7% — where do you land?"* asks for
a belief about the business; a verdict asks for agreement with us.

**2. The valuation methods stop being a valuation and become a cross-check.**
Consistent with §8 (retire `valuation_method_weights` and the blend; retain
`methods_vs_price`), but stated positively because the retirement alone reads as
a deletion. Forward P/E, PEG, comps and sum-of-parts answer the SAME question the
frontier asks, and they answer it **without sharing the DCF kernel** — which is
what makes them evidence rather than decoration. AVGO, measured: *"Our methods do
not reach today's price"*, 0 above, 2 below. The frontier says the price needs
p95 growth; two independent instruments agree it is not reached. That corroborates
far better than one blended target, and it is already computed.

**3. Bear/base/bull keep their shape and change their source** (§2.4, unchanged
in substance, restated here because the build read it as retirement): three
positions on one frontier at one price, not three prices. `scenario_cluster` was
re-pointed in 1.3; `ScenariosTab` keeps its layout.

**4. One pipeline, one entry point.** Today narration hangs off `run_lead_analyst`
and falsifier triggers hang off `expectations_pipeline`'s persist path — so a
user-triggered analysis writes a narration and NO triggers, and the R1 clock does
not start no matter what `XE_SCENARIO_TRIGGERS_ENABLED` is set to. (Measured: the
AVGO run wrote zero trigger rows with the flag on.) Inversion, claim typing,
narration and falsifiers become one call, invoked on user-triggered analysis and
by manual batch. Nothing in it requires the Lead Analyst.

**Where the surviving surfaces land** (`SymbolPage` today: brief / Your View /
street / company / sources):

| Surface | Fate |
|---|---|
| `ImpliedExpectations` | becomes the LEAD of the brief; currently third |
| `ScenariosTab` | re-pointed to the three frontier positions |
| `DemandComposition` | the "a, b, c must happen" layer — already the required path's components |
| `CatalystsTab` | splits: catalysts -> preconditions, risks -> falsifiers with observable/threshold/deadline |
| `ValuationTab` | blend retired; keeps `methods_vs_price` as the cross-check |
| `StreetArea` | retained, demoted to an external reference class — never an input |
| `SourcesArea` | promoted: it is the ledger backing the mechanism claims |
| `IdeaLab` / "Your View" | home of the user's authored view, and therefore of the gap |
| `SymbolHero` | leads with `view`, `conviction`, `target_range`, upside — all §8-retired |

**What this does not change.** The layer boundary in §1 stands unaltered; this
revision is what it always implied, applied to the one place the build had not
followed it. The deterministic core, the abstention routing, the seat/claim/notch
stack and the forward ledger are untouched.

## Revision note — v1.1 → v1.2

The 2.7 gate ran, passed as written, and the pass was an artifact. Chasing it
produced the finding that changes §2.2–§2.5 and §5: **the harness was asking the
model for a calibrated magnitude — the one thing it cannot supply** — and the
codebase already contains the pattern that fixes it.

Full evidence in `gate27-root-cause-harness-not-ordering-2026-08-29.md`. The short
version: across replicates of *identical* evidence, AVGO reversed sign on all four
drivers while KO's `g0` held at −4 six times out of six. The layer is stable where
general knowledge suffices and collapses where the evidence must actually be
reasoned from. Ordering was the trigger; the causes were (1) evidence tiered by
provenance so `"Segment Gaming is 4.2% of revenue"` licensed a full-sigma move,
(2) no feedback on what a notch does, (3) a magnitude range that is partly inert,
and (4) kernel parameters as objects of judgement.

What changes:

- **The LLM supplies direction and mechanism, never magnitude** (§2.2a). This is
  `submit_narrative_sensitivity`'s proved contract, which the inversion seat had
  re-broken — the same defect that once had the agent inventing `magnitude_dollar`
  until five of eight drivers carried a figure tracking the share price.
- **The engine sizes the step**, from a published constant, refined only where a
  cited claim carries a quantity the engine can read (§2.2b).
- **Evidence is gated by relevance, not provenance** (§2.2c). Measured gate:
  `polarity ≠ neutral AND horizon ≠ None` keeps 109/173 claims and drops the
  segment-share descriptors.
- **2.7b and 2.7c are superseded, not run** — they would measure the wrong thing
  more precisely (§7).

## Revision note — v1 → v1.1

Two corrections, both from the Phase 2.1 result rather than from argument.

**1. An off-frontier position is the product, not an error.** v1 had the arclength
cap *reject* an authored point that could not sit on the frontier. That discards the
single most decision-relevant statement the analyst makes. Phase 2.1 measured a 37%
off-frontier rate and found it structured — ADBE, EOG and CTSH authored positive
growth against frontiers lying entirely below zero; AMD authored 20% against a price
requiring 33.9–46.9%. Those are not authoring failures. They are disagreements with
the price, currently dressed as scenarios and silently converted into a DCF number.
§2.4 now carries **two typed position kinds** — `on_frontier` (selection within the
price-consistent set) and `off_frontier` (an explicit statement that the price is
not reachable) — and §2.5 re-founds the valuation as a *consequence* of a stated
disagreement rather than as a free-standing forecast.

**2. Build complete, then validate forward.** v1 gated Phase 2–3 on an
earnings-season measurement. That is backwards for this repo: the forward ledger,
the theme ledger and the Arm C track all seal a pre-registered claim and let it
accrue while the build continues. §7 is re-sequenced accordingly — the
earnings-resolved measurements become a pre-registration written **before** the
build, with the bar stated in advance, and the build does not wait on them. The
K-replicate variance eval (§3.3) stays a pre-ship gate because it costs a day and
some LLM spend, not a quarter.

---

## 0. What was verified, and what was not

Re-derived directly from code and committed artifacts:

| Claim | Verified |
|---|---|
| Frontier: 122 names, 77 with a frontier, median span 17.11pp, 97.4% >5pp, 0 below 2pp | Yes — and **re-verified under corrected parity 2026-08-29**: 82 frontiers, median span 16.8pp, 95.1% >5pp. The underdetermination result is robust to the kernel correction; only the implied-CAGR *level* moved (12.4% → 11.3%, as a lower after-tax WACC should). |
| Kernel coverage 95/122; 27 produce no kernel at all | Yes — same artifact |
| Segments: 71/122 present, 46 reconcile (37.7%), MSFT 2.00x, AMZN 1.99x, LI 6.99x, MET 0.03x | Yes — `segment-reconciliation-2026-08-28.txt` |
| `scenario_triggers` never ran | Yes, structurally: `XE_SCENARIO_TRIGGERS_ENABLED` absent from `config/prod-parity.env`, defaults `"0"` in both `expectations_pipeline._scenario_triggers_enabled` and `scenario_watcher._enabled` |
| `ASSUMPTION_OVERRIDE_TOOL_ENABLED` unset in prod | Yes — absent from parity file, `_flag()` default off |

**Not verified by live run.** Runtime claims — 0.17pp implied-growth change per 1%
price move; MSFT 31.2% all-channels-off vs 19.3% prod; the +2.6pp implied-vs-consensus
bias — are carried from the session that measured them. Every claim below that depends
on a live run is flagged as a gate, not an assertion.

### Three findings not previously recorded

1. **`expectations_inversion._flag_brief_enabled` was dead and divergent.** It read
   `XE_IMPLIED_BRIEF` with default `"0"`; `quant_briefing._implied_brief_enabled` and
   `config.py` both read the same variable with default `"1"`. Nothing called it. A
   second reader of one env var with the opposite default is the same bug shape that
   produced the five config divergences `config/prod-parity.env` was built to close.
   *Fixed 2026-08-28 (`cf0b5dc0`) — removed, plus two stale "default off" comments.*

2. **`fetch_latest_implied` has no freshness and no kernel guard.**
   `quant_briefing.py:1643` prefers the newest persisted row regardless of age, of the
   spot it was solved against, or of the kernel that produced it — then renders it under
   the heading "what the current price is pricing in". The payload carries
   `kernel_config`; nothing compares it to today's. Given kernel config dominates price
   by ~70x, this is the larger staleness risk and it is live now. Note the trap already
   in `git log`: *"The freshness guard was guaranteeing a staler price than the one it
   rejected"* — the fix is **recompute-on-mismatch**, not reject-on-mismatch.

3. **The measurement artifact under-describes its own kernel.** `kernel_flags` in the
   frontier artifact carries 4 keys (`MARGIN_START_LATEST`, `GROWTH_REINVESTMENT`,
   `BUYBACK_ENABLED`, `EXIT_MULTIPLE_ENABLED`). The engine's `kernel_config` carries 6,
   including `quality_exit_premium`, `margin_headroom`, and both `exit_mult_scale_global`
   (0.7) and `exit_mult_scale_sector` — the exact scale whose 1.0-vs-0.7 divergence
   produced the 31.2%/19.3% split. The artifact built to be self-describing omits the
   field that caused the incident.

### The frontier is a slice, not the solution set

`implied_frontier._solve_cagr_for_margin` freezes `lam` and `T` at the point solution
and varies only `(g0 → cagr, mstar)`. The true solution manifold is 3-dimensional. The
17.1pp median span is a **lower bound** on the underdetermination. This should be stated
in published copy — it is the more honest and the more defensible claim.

---

## 1. Layer boundaries — derived from the underdetermination

One equation, four unknowns. The price identifies a **manifold**; the prior identifies a
**point on it**. That is not a modelling inconvenience, it is the epistemic structure of
the product, and the layer boundary should be drawn along it:

> **Anything that is a function of the price is deterministic and universe-wide.
> Anything that selects among price-consistent alternatives is judgment.**

**Deterministic, universe-wide, no LLM, byte-reproducible given
`(spot, kernel_id, cohort_snapshot_id)`:**

- the kernel (`implied_price`), the solve (`_solve_regularized`, `_bisect_g0`), the WACC chain
- the frontier (`implied_frontier`) — the set of price-consistent `(growth, margin)` pairs
- the **prior-only point**: the min-Mahalanobis solution — what the base rates alone say
- cohort priors, percentiles, `cohort_snapshot_id`
- the required path (year-by-year revenue and margin), currently computed inside
  `implied_price` and thrown away
- the segment decomposition (`implied_decomposition`) and its hard reconciliation gate
- the not-invertible routing and abstention

**LLM, per-run, variable:**

- **which point on the frontier to argue for** — expressed as a bounded notch on the
  prior, never as a driver value
- **mechanism assertions** with a mandatory observable, threshold and deadline
- **reference-class contests** — recorded, never applied per-run

The LLM never emits a price, a growth rate, a margin, a percentile, or a probability. It
emits displacements and falsifiers.

This is not a new pattern in this codebase. `forecast_seats.py` already does it and is on
in production (`XE_SEATS_ENABLED=1`): price-blind pack, tier-capped notches in 0.25σ
units, `cited_claim_ids` licensed by `claim_typer`, and a deterministic validator that
**clips and drops** rather than re-prompting. Track B is the only place still using the
pre-seat pattern.

**Why the boundary sits here and not one step out.** Today's
`propose_scenarios` → `run_scenario_valuation` lets the LLM author `growth_cagr` and has
the engine price it. But a free-authored growth rate has *no guaranteed relationship to
the price being valued*. The engine will happily price a growth path lying entirely off
the frontier — meaning the scenario, as an object, is not a statement about what this
price requires. It is a separate DCF that happens to run on the same ticker. That is
precisely why the two tracks do not meet: they are not describing the same constrained
object.

---

## 2. The handoff — the Expectations Card

### 2.1 Engine → LLM (fixed input, identical across replicates)

```
ExpectationsCard {
  as_of, symbol, region
  card_id                    # sha256 over everything below — the replicate key
  kernel_id                  # sha256(kernel_config ⊕ module version)
  kernel_config              # the existing dict, ALL 6 fields
  cohort_snapshot_id         # the nightly base-rate build this card reads

  spot, spot_ts, wacc, wacc_chain

  frontier {
    points[]                 # {terminal_margin, margin_delta_pp, implied_5y_cagr}
    cagr_range, at_flat_margin_cagr
    frozen: {lam, T}         # STATED: this is a slice, not the manifold
  }

  prior_point {              # the base-rate answer, before any judgment
    g0, lam, mstar, T, implied_5y_cagr, terminal_margin
    chosen_by: "min_mahalanobis_to_cohort_prior"
    percentiles { growth_5y, g0, margin_delta_5y }   # ← THE headline base-rate fact
  }

  prior { g0:{mu,sd}, lam:{mu,sd}, mstar:{mu,sd}, T:{mu,sd},
          cohort_key, cohort_level, n, low_confidence }

  required_path[]            # {fy, revenue, ebitda_margin} — NEW, from implied_price
  decomposition              # ok+segments, or {ok:false, reason, ratio}
  dual { consensus_growth, implied_wacc, implied_erp }
  claims[]                   # claim_typer: {claim_id, tier, notch_cap, driver, source_ref}
  invertible, not_invertible_reason, sector_methods
}
```

### 2.2a The contract: direction and mechanism, never magnitude

The layer returns *which driver, which way, through what mechanism, citing what*.
It never returns how far. That is not a stylistic preference — it is the only
version of the contract the measurements support:

- A calibrated notch requires knowing what a notch **does**, and the layer has no
  feedback channel, during a call or across calls.
- Much of the magnitude range is **inert** — `g0` notches of −2, −3, −4 and −6 all
  resolve to the same point on MSFT — so part of any magnitude we solicit is noise
  by construction.
- The one place this codebase already asks for magnitude-free judgement,
  `submit_narrative_sensitivity`, produced **40/40 agent-supplied `maps_to`** across
  five inputs with every magnitude measured. Its docstring is the contract:
  *"You supply the judgement — which drivers matter, how they work, and which input
  carries them. The engine supplies the magnitude."*

```
ExpectationsResponse {
  position: "on_frontier" | "off_frontier"

  assertions: [ {
    driver: g0|mstar|lam|T
    direction: "higher" | "lower"       # NOT a magnitude
    mechanism: str                      # what makes this business differ from
                                        # its cohort, in business terms
    kind: "conditioning" | "mechanism"  # the epistemic fork, typed (§4.3)
    cited_claim_ids: [str]              # ≥1 RELEVANCE-GATED claim, else dropped
  } ]

  disagreement: {...} | null            # off_frontier only; see §2.4a
  abstain: bool, abstain_reason
}
```

`delta_sigma` is gone from the contract. Nothing the layer returns is a number the
engine did not compute.

### 2.2b How the engine sizes it

Direction alone is useless unless the engine turns it into a move, and the move has
to be reproducible:

1. **A published constant step**, `XE_ASSERTION_STEP_SIGMA` (proposed 0.5σ), applied
   in the asserted direction. One assertion, one step. Reproducible, bounded, and it
   places the entire calibration burden on the engine rather than on a model that
   cannot see the result.
2. **Arithmetic refinement where a cited claim carries a readable quantity.** When
   the claim says *"we expect Q3 revenue to grow to $29.4B"*, the implied rate is
   computable and the engine uses it instead of the constant. That is measurement,
   not judgement, and it needs no calibration from the model.
3. **Never a magnitude the model asserted**, because there is nowhere for one to
   come from.

Repeated assertions on the same driver do **not** compound — the step is per driver,
not per assertion. Otherwise the layer could manufacture displacement by restating
one mechanism four ways, and the earlier probe showed it will restate.

### 2.2c Evidence gated by relevance, not provenance

`claim_typer` tiers by source reliability, so `"Segment Gaming is 4.2% of revenue"`
arrives tier A with a ±4 cap — true, audited, and carrying no information about
whether the company compounds at 19.3% for five years. Measured, only **15–24%** of
each pack said anything forward-looking, and at that ratio whichever informative
claim happens to be salient dominates the answer.

The gate, measured across the four gate symbols and deterministic:

```
licenses an assertion  ⟺  polarity ≠ neutral  AND  horizon ≠ None
```

Keeps **109/173 claims (63%)** — the guidance changes, the pricing-power findings,
the filing risk warnings — and drops the segment-share descriptors, which are
neutral and horizon-less by construction.

This gate is a floor, not the finished article: 63% is still generous, and relevance
to *this* question is narrower than "directional and dated". But it removes the
class of claim that licensed maximum-strength moves on no information, and it is
computable with no model call.

### 2.2 LLM → Engine (superseded by §2.2a — retained for the record)

```
ExpectationsResponse {
  position: "on_frontier" | "off_frontier"   # ← declared, not inferred

  notches: [ {                         # on_frontier: selection WITHIN the set
    driver: g0|mstar|lam|T
    delta_sigma: int ∈ [-4, +4]        # capped by cited claim's tier (A±4/B±2/C±1)
    widen_sigma: int ∈ [0, +2]         # may only WIDEN a prior, never tighten it
    kind: "conditioning" | "mechanism" # ← the epistemic fork, typed
    cited_claim_ids: [str]             # ≥1, else DROPPED (existing validator)
  } ]

  disagreement: {                      # off_frontier ONLY; required when declared
    driver: g0|mstar                   # which requirement we reject
    our_value: float                   # the path we believe, in the same unit
    why_unreachable: str               # must cite the base rate, not an opinion
    cited_claim_ids: [str]
  } | null

  mechanisms: [ {
    statement                          # "for this to hold, capex must sustain $X"
    acts_through: g0|mstar|lam|T
    direction: up|down
    falsifier { observable, source_table, comparator, threshold, unit, deadline }
    n_basis: null                      # explicit: n=1, forward-validatable only
  } ]

  reference_class_contest: [ {dimension, argument, cited_claim_ids} ]  # RECORDED, NOT APPLIED
  abstain: bool, abstain_reason
}
```

Every field is an **input to a recomputation**. Nothing here is publishable as-is.

### 2.3 What the engine does with it

1. Apply notches to `(mu, sigma)` → posterior prior. Reuse
   `forecast_aggregator._apply_posterior_to_prior` — it already does Gordon caps, glide
   consistency and sd floors.
2. **Re-solve the same inversion against the same spot.** New drivers, new point — *on
   the same frontier*, by construction.
3. **On-frontier:** clip to the cap (§3.2) and report the displacement.
   **Off-frontier:** do not clip and do not reject — price the authored path (§2.5)
   and report the gap.
4. Publish: required path at the authored point, its displacement from the prior-only
   point, the re-derived segment requirement, and the notch ledger.

Nothing the LLM says can move the frontier. The frontier is price ⊕ kernel. Either the
point moves within it, or the analyst says the set is unreachable — and says so
explicitly. **The published set is deterministic; the position taken against it is
judgment; the ledger states the distance.**

### 2.4 What scenarios become

Bear/base/bull stop being three prices and become **three positions on one frontier at
one price**:

- **bear** — low-margin / high-growth end: "for this price to be right without margin
  expansion, revenue has to do 25.1%"
- **base** — the prior-only point (or the authored point, labelled)
- **bull** — high-margin / low-growth end: "with +10pp of margin, 4.5% revenue growth
  clears it"

Three answers to *"which way could this price be right"*, not three targets. The fourth
object — the only one carrying a different price — is the falsified case: what the price
becomes when the required path leaves the base-rate distribution.

### 2.4a The two position kinds

Phase 2.1 measured that a fifth of authored base cases already lie off the frontier,
and that the misses are directional rather than random. (Originally reported as 37%
with the misses concentrated in narrow-frontier names; re-run under corrected parity
the rate is **22%** and there is **no** concentration by span —
`corrected-parity-rerun-2026-08-29.md`. The directional split survives, which is what
this section rests on.) They are not errors to be clipped
away — they are the analyst disagreeing with the price without saying so. So the
disagreement is typed and published:

**`on_frontier` — "this price could be right, and here is which way."** The authored
point is a member of the price-consistent set. Bounded by §3.2. The published claim is
a *selection*: within a 17.1pp range of price-consistent paths, we think it is this
one, and here is the mechanism.

**`off_frontier` — "we do not believe this price is reachable, by this much."** The
authored path is not a member and is not made one. The published claim is a *gap*:

> The price requires AMD to compound revenue at 33.9–46.9% for five years — the p97
> of its cohort's realised forward outcomes. We think it does 20%. The gap is 13.9pp,
> or 1.08× the entire width of the price-consistent range.

That statement is more useful than any target price, and it is what the analyst was
already saying in 17 of 46 replayed runs — silently, inside a scenario bundle, where
it came out the other end as a DCF number that reads like a valuation.

**The burden of proof flips with the base rate.** This is what keeps an off-frontier
call from being an opinion. If the price requires something ordinary — p40, p55 — the
disagreement carries the burden and needs a mechanism claim with a falsifier. If the
price requires p95+, the *reachability* carries the burden, and an off-frontier
position is close to the default reading. The percentile is already computed; it
licenses the disagreement rather than merely decorating it.

This is also the better ACC capture prompt. "Dawo says the price needs 34% and thinks
20% — where do you land?" asks the user for a belief about the business. A verdict
asks them to agree with us.

This is what `scenario_cluster.py` should be, and it is a re-point rather than a rewrite:
it already produces `{kind, dominant_driver, driver_readout, trigger{metric, comparator,
threshold, unit, deadline}}`. Today those are quantile slices of an MC fair-value
distribution — three prices. Re-point the source from
`run_dcf_distribution(return_draws=True)` to the frontier points and the shape survives.

### 2.4b Two things the build measured that the design got wrong

**Membership is price reproduction, not membership of the published range.**
Built as `resolve_expectations.resolve`, the re-solve applies notches to the prior
and runs the same Newton-KKT solve against the same spot — so the judged point is
price-consistent by construction. Measured on MSFT: a `+4` notch on `g0` re-solves
to 23.2% CAGR and reproduces **$505.66 against a $505.43 spot**, yet falls *outside*
the published `cagr_range` of 15.2–19.3%, because `implied_frontier` freezes `lam`
and `T` at the prior-only solution and the re-solve moves them.

The published range is a 1-D slice; the re-solve moves in 3-D. Testing a re-solved
point against the slice would file legitimate judgements as disagreements and
**contaminate the off-frontier population R3 scores**. So `off_frontier` is never
inferred from geometry — it is declared by the seat and means *"we do not believe
this business runs this trajectory"*, a claim about the business that no amount of
re-solving can produce. (Phase 2.1's use of the range is unaffected: it tested
*freely authored* rates that were never solved against spot, and the slice is a
conservative proxy there — which is why its 37% is an upper bound.)

**Notches saturate, so displacement is not linear in conviction.** Measured on MSFT,
`g0` notches of −2, −3, −4 and −6 all land on the *same* point (17.976% CAGR, g0
24.479%); only −1 differs. Past roughly half a sigma downward the price constraint
absorbs everything further. Two consequences:

- The arclength clip must **bisect**, not scale once. A single `κ/frac` pass left
  `mstar` at 0.87× span while reporting the cap had bound — a cap that reports
  success without binding. With bisection every `on_frontier` row lands just under
  κ (0.4965, 0.4938, 0.4982 measured).
- Risk #1 ("the re-solve is ceremony") has a sharper form than the doc stated: it is
  not only that notches may be *small*, it is that beyond a threshold they are
  *inert*. The 2.7 gate should report the notch magnitude at which each driver
  saturates, not just the dispersion.

### 2.4c The seats do not speak the inversion's language — 2.7 cannot run yet

Found by a K=2 spend probe before committing to the full gate, and it invalidates
an assumption running through §2.2–§2.4.

`forecast_seats.DRIVERS` is `("growth_y1", "growth_2_5", "margin", "terminal")`.
The inversion solves `("g0", "lam", "mstar", "T")`. They are **two different
models**: seat notches flow through `_apply_posterior_to_prior` into
`params.growth_y1` etc., which is the prior `run_dcf_distribution` reads to build
the Monte-Carlo *fair-value distribution*. Nothing connects them to
`implied_price`.

So a seat's notches, handed to `resolve_expectations`, are silently discarded as
unknown drivers — every replicate returned displacement `0.0` and the gate
reported a spurious PASS with SD = 0, because nothing had been applied.

The design said the judgement layer notches the inversion prior. **No such layer
exists yet** — it is `propose_prior_notches`, which is Phase 3.2 tool work. What
exists is a judgement layer for a different model. The consequences:

- **2.7 as specified cannot run.** It gates a layer that has not been built.
- A naive seat→inversion mapping is lossy and dangerous, not merely incomplete:
  `growth_y1 → g0` is direct and `margin → mstar` is direct, but
  `growth_2_5 → lam` **inverts sign** (more years-2-5 growth means a *slower*
  fade, i.e. lower lambda), and `terminal` has no counterpart at all because
  `g_term` is fixed in the projection context rather than solved. A mapping
  written without noticing the sign flip would apply every durability judgement
  backwards.
- The two engines have to be reconciled deliberately — either a documented
  mapping with the sign convention asserted in a test, or an inversion-native
  seat persona. That is a decision, not a detail.

What *can* be measured cheaply today is the dispersion of the deployed seat layer
against the MC prior it actually feeds. That is a real gate on a real production
path (`XE_SEATS_ENABLED=1`), it reuses this harness unchanged, and it is honestly
a different question from the one §2.7 asks.

### 2.5 Where the valuation comes back

An off-frontier position raises the obvious next question — *so what is it worth?* —
and that is where a price legitimately re-enters, but as a **consequence of a stated
disagreement rather than as a free-standing forecast**:

```
value_under_our_view = implied_price(ctx, drivers_at_our_authored_path)
```

Same kernel, same WACC, same spot-reproducing machinery — only the driver vector
differs. The output is a conditional, and it should be published as one: *"if AMD
compounds at 20% rather than the 33.9% the price needs, the same model that
reproduces today's price returns $X."*

That is the one construction under which a number like $X is honest here. It is not a
target, not a forecast and not probability-weighted. It is the arithmetic consequence
of a disagreement the user can see, evaluate, and reject — and if they reject the
20%, they can watch the number move, which is what `whatif_valuation` and
`valuation_blend.compute_blend` already do.

An `on_frontier` position has no such number by construction, because it does not
disagree with the price. Its output is the required path and its percentile. **A run
that produces a price and a run that does not are saying different things, and the
absence is informative** — today every run produces a price whether or not it has
anything to disagree about.

---

## 3. Reproducibility vs judgment

### 3.1 Two artifacts, two warranties, never merged

| | Reproducible claim | Authored position |
|---|---|---|
| Content | frontier, range, required path, prior-only point, percentiles, decomposition | authored point, mechanisms, falsifiers |
| Determinism | byte-reproducible given `(spot, kernel_id, cohort_snapshot_id)` | run-varying |
| Coverage | universe-wide, nightly | per-surfaced-symbol |
| Warranty | measurement — "this has happened p61 of the time" | judgment — "we think it lands here, because" |
| Stamp | `kernel_id`, `cohort_snapshot_id` | + `card_id`, `notch_ledger`, `run_seed` |

**The headline percentile is always the prior-only one.** This is the single most
important rule in the design. A mechanism notch moves the point, and the percentile moves
with it — at which point judgment is wearing measurement's clothes, the failure that
would discredit the product. So: publish the prior-only percentile as the base-rate fact,
and the authored point as a *displacement from it*, with its own percentile shown
secondary and explicitly labelled "under our stated assumptions". Two numbers, two
labels, never averaged.

### 3.2 The bound on overrides — and where it deliberately does not bind

`delta_sigma` alone is the wrong bound. A notch is denominated in prior sigma; a thin,
`low_confidence` cohort has a *wide* sigma; so the same notch moves the point **furthest
where we know least**. Exactly backwards.

Bound it twice:

1. **Tier cap** (existing) — `claim_typer._TIER_NOTCH_CAP` A±4 / B±2 / C±1, clipped by
   the deterministic validator.
2. **Frontier arclength scale** (new) — `|cagr_authored − cagr_prior_only|` reported
   as a fraction of `frontier_span`, always, on every run.

The second is self-scaling and states itself honestly in copy: *"our judgment moved the
required growth rate by 4.1pp inside a 17.1pp price-consistent range."*

**It binds only on `on_frontier` positions.** There it is a clip at κ = 0.5: a
selection claiming to describe the price may not wander most of the way across the set
it claims to describe. On an `off_frontier` position it binds on nothing — the
displacement is the *content* of the claim, and clipping it would delete exactly the
statement the position exists to make. AMD at 1.08× span and ADBE at 8.3× span are
published as 1.08× and 8.3×, not clipped to 0.5×.

So the same denominator carries two different sentences:

| Position | Reading |
|---|---|
| `on_frontier`, 0.24× span | "within the price-consistent range, we think it lands here" |
| `off_frontier`, 1.08× span | "we are a full range below anything this price allows" |

κ = 0.5 is a published constant for the clip, not a tuned one, and should be set from
the §3.3 dispersion measurement rather than chosen in advance.

This replaces `_SCENARIO_GROWTH_DEVIATION_CAP` (±15pp) and
`_SCENARIO_MARGIN_DEVIATION_CAP` (±500bps) at `analyst_tools.py:5515`, which are
deviations from a *calibrator base* that has no relationship to the price.

### 3.3 Making variance visible and scored

**Visible:** every published run carries `position`, `judgment_displacement_pp` and
`displacement_frac_of_span`. A run where the LLM moved nothing says so; a run that
disagrees with the price says that instead, with the size of the disagreement attached.
The universe-level **off-frontier rate is itself a published diagnostic** — Phase 2.1
measured 37% under the current architecture. An analyst that never disagrees with the
price is useless and one that always does is noise, so the rate belongs on a dashboard,
not in a footnote.

**Scored:** `assumption_ledger.py` already does the hard part — it records growth/margin
per scenario and resolves against realised fundamentals anchored on
`base_period_end + N years + _FILING_LAG_DAYS`, with the reasoning (the DCF predicts a
business, not a price) already in its docstring. Three changes:

1. Re-point `record_forecast_assumptions` from the LLM-authored bundle to the
   **re-solved** point.
2. **Write two rows per run**: the authored point and the prior-only point.
3. Score the difference.

That third line is the most important number in the system: *does the judgment layer beat
the prior?* It needs no new machinery — the prior-only point **is** the naive seat, and
`forecast_aggregator._fetch_cell_skill` / `_seat_weight` already down-weight seats that
fail to beat naive on their `(sector, horizon)` cell.

**Before any of this ships:** the K-replicate eval. Run the LLM layer K times on one
frozen `card_id` and measure dispersion of `implied_5y_cagr` as a fraction of frontier
span. Run half the replicates bull-framed and half bear-framed, because the asymmetric
persuadability is already measured. If dispersion ≈ span, the layer is noise and Track A
should ship alone. **State the bar before looking.**

---

## 4. Falsifiers

### 4.1 Distance from the required path, not a quarterly miss

A five-year path is not falsified by one print. The correct object: **a quarterly print
updates the growth rate still required over the remaining horizon; the claim is falsified
when that required forward rate leaves the base-rate distribution.**

With `required_path[]` published, this is arithmetic:

```
required_forward_cagr(t) = (R_target_5y / R_realised(t))^(1/(5−t)) − 1
falsified when  percentile(required_forward_cagr(t) | cohort) > P_max     # e.g. p95
```

Legible and proportionate: *"a 2% revenue miss does not falsify this. After two quarters
at this run-rate, clearing the implied path needs 24.1% for the remaining 4.5 years,
against a cohort p95 of 21% — that is where the price stops being consistent with any
path the cohort has produced."*

**Built 2026-08-28, and the measurement reframed the object.** Implemented as
`scenario_cluster._path_falsifier`, the p95 test turns out to be *bimodal*: MSFT
fires only below −25.5% year-1 growth (its required 19.3% sits far under the cohort's
p95 of 34.2%, so almost any print leaves the remainder reachable), while AVGO fires
below +43% (its required path already sits AT the cohort ceiling, so an ordinary print
puts the remainder out of reach). Those are not two broken thresholds — they are one
true statement about **fragility**, and the threshold alone says it badly.

So the published object is the **headroom**: how large a year-1 shortfall the path can
absorb before the remainder leaves the reference class. Measured across eight names:

| | y1 required | headroom | |
|---|---|---|---|
| AVGO | 45.7% | **2.7pp** | fragile to one print |
| GOOGL | 19.1% | 25.6pp | resilient |
| META | 16.1% | 32.9pp | resilient |
| AMZN | 18.2% | 38.4pp | resilient |
| NVDA | 33.4% | 43.2pp | resilient |
| MSFT | 27.5% | 53.1pp | resilient |
| AAPL | 22.2% | 58.7pp | resilient |
| KO | 22.9% | 61.9pp | resilient |

*"This price is fragile to one print — year-1 growth has 2.7pp of room before the
remaining four years need more than the cohort has produced"* is a sharper claim than
any threshold, and it separates the eight names cleanly.

**The two position kinds resolve differently, and off-frontier resolves faster.**

- `on_frontier` — falsified when the *required forward* rate leaves the base-rate
  distribution. Slow by construction: it is a claim about the whole horizon.
- `off_frontier` — resolved when realised growth lands on one side or the other of a
  gap that is already stated. AMD at 20% against a required 33.9% does not need five
  years; a few prints put the run-rate decisively inside or outside. This is a genuine
  point forecast with a stated counterparty (the price), and it is **the cleanest thing
  in the system to score** — which makes the off-frontier population the natural first
  cohort for the forward ledger.

### 4.2 Wiring into existing Phase 4 machinery

All four pieces exist and are correct in shape. Only the object they hang off is wrong,
and one flag is off.

- `scenario_cluster._build_trigger` — change `threshold` semantics from a driver *level*
  to `required_forward_cagr_exceeds_cohort_p{N}`. `_DRIVER_META` and the
  `{metric, comparator, threshold, unit, deadline}` shape survive.
- `scenario_watcher` — already fires fundamentals at the next earnings print and prices
  on a cross. No change.
- `belief_update` — already reacts proportionately, `trigger_fired` in `_MAJOR_EVENTS`.
  No change.
- `examined_conviction_bridge.resolve_convictions_for_trigger` — already resolves the
  user's adopted falsifier. This is the ACC unification and it is already built.
- `forecast_resolver` + `scoring.pinball_loss` — already score `fundamental_path` per
  printed quarter. The required path drops straight in.

**The single highest-leverage change in this document is turning
`XE_SCENARIO_TRIGGERS_ENABLED` on.** Five files exist, the table has zero rows, and the
north-star metric depends on it.

### 4.3 Conditioning vs mechanism, enforced by type

- `kind: "conditioning"` — requires a reference class with an `n`. Rendered with the n.
  Validatable historically **before** shipping. May cite a percentile.
- `kind: "mechanism"` — requires a `falsifier{observable, threshold, deadline}` or it is
  rejected at the tool boundary. Rendered as `n=1, forward-validatable only`.
  **May not cite a percentile.**

The epistemic fork made structural rather than editorial. It is also why
`real_economy_map` and `value_chain_taxonomy` must connect as *falsifier sources* —
supplying the observable and threshold for a mechanism claim — and **not** as prior
shifts. Turning "capex is accelerating" into "the growth prior shifts by X" needs an
estimated mapping with an n. `regime_conditioner`'s own docstring records that its v1
spec **failed a pre-registered A/B bar** on the PIT grid and had to be rewritten. That is
the local base rate for this class of estimate, measured. Treat it as a gate.

---

## 5. The tool surface

What the reconciler actually enforces
(`analyst_tools._reconcile_scenario_pipeline_checks`, line 8308) differs from what the
prompt declares mandatory, and the difference lowers the blast radius:

**Enforced:** `understand_symbol`, `segment_model` (conditional), `propose_scenarios`
(3 bundles), `run_scenario_valuation` ×3, `run_scenario_stress`,
`adversarial_challenge`|`bear_cases`, `bull_champion`|`bull_cases`,
`submit_narrative_sensitivity` (line 9932), `finalize_report`.

**Prompt-only, NOT enforced:** `submit_valuation_scorecard`, `reconcile_scenario_methods`.

### ⚠️ Delete — THIS TABLE IS WRONG, corrected 2026-08-29

A blast-radius survey (`phase32-tool-surface-blast-radius-2026-08-29.md`) found
that three of the four "deletable" tools are **load-bearing for measurement**,
not decorative. The table below is retained as written because the reasoning it
records — "not reconciler-enforced, therefore safe" — is itself the error, and
worth seeing:

| tool | this table said | actually |
|---|---|---|
| `submit_valuation_scorecard` | delete, not enforced | **load-bearing** — its rank midpoint sets `valuation_rank` (`analyst_tools.py:7979`), which is SEALED into `verdict_outcomes` |
| `run_scenario_valuation` ×3 | delete | **load-bearing** — two registered evals plus `valuation_backtest`, and it feeds the live `/valuation/blend` route |
| `run_scenario_stress` | delete (UI consumer noted) | **load-bearing** — one of ten gates in `pipeline_compliant_ok`, the dashboard "Comp" column, plus the hybrid-valuation anchor |
| `reconcile_scenario_methods` | delete, not enforced | **the only safe one** — and removing it renumbers the user-visible progress bar |

**Why the reasoning failed: "not enforced by the reconciler" was mistaken for
"nothing depends on it".** Enforcement and consumption are unrelated. Worse, the
enforcement facts were themselves wrong — the reconciler's own docstring claimed
it checked `run_scenario_valuation` and it never has, so the audit that produced
this table was reading documentation that lied.

### Delete (original, superseded)

| Tool | Why |
|---|---|
| `submit_valuation_scorecard` | Scores 6 dimensions across authored scenarios — pure output of the retired verdict goal. Not reconciler-enforced. Check the `checklist` consumer near line 7958 before cutting. |
| `reconcile_scenario_methods` | Not enforced. Its entire job is re-blending, and the blend is retired. Only surviving output is `reconciliation_insights` prose. |
| `run_scenario_valuation` ×3 | Three method-blends per scenario. Replaced by one `resolve_expectations` re-solve. |
| `run_scenario_stress` | Produces `{min, max, mean, expected_price, risk_reward_ratio, upside_pct}` — every field is the retired shape. **Has a live UI consumer** (`checklist_json.stress_summary` → Valuation tab "Scenario Stress"). Surface change, not a clean deletion. |
| `_SCENARIO_GROWTH_DEVIATION_CAP` / `_SCENARIO_MARGIN_DEVIATION_CAP` | Replaced by the tier cap ⊕ the arclength scale. Note these are *deviation-from-calibrator* caps with no relationship to the price, so today they clip precisely the disagreements §2.4a exists to publish. |
| `expectations_inversion._flag_brief_enabled` | Dead and divergent (§0). **Done — `cf0b5dc0`.** |
| `understand_symbol.valuation_method_weights` | Feeds `_blend_scenario_valuations`. Verify no surviving consumer, then cut. `method_limits` stays — it legitimately zeroes methods on the `methods_vs_price` panel. |

### Re-point

| From | To |
|---|---|
| `propose_scenarios` (growth_cagr, margin_y5, terminal_growth, wacc_risk_premium_bps, forward_pe, peer_multiples, exit_multiple, optionality) | **`assert_driver_direction`** — driver, direction, mechanism, cited claim_ids. Deletes seven authored numeric fields and does **not** replace them with an eighth. (v1.1 called this `propose_prior_notches`; that name still implied the model sizes the move, and 2.7 measured that it cannot — §2.2a.) |
| `adversarial_challenge` / `bull_champion` (prose cases) | **dissent-from-a-fixed-input** — given the *same* card and the *same* point, name the one notch you would reverse and its falsifier. Both sides emit the same object, so their magnitudes are comparable. The structural fix for measured asymmetric persuadability: symmetric, bounded, typed dissent instead of free prose. |
| `finalize_report` | Strip `target_low/base/high`, `per_scenario_blended_prices`, `scenario_probabilities`, `expected_price`, `risk_reward_ratio`. **Keep `view`** — derive it deterministically from `methods_vs_price` ⊕ required-path percentile, never from prose. |

### Keep unchanged

`submit_narrative_sensitivity` — already the target pattern and the proof it works:
*"You supply the judgement — which drivers matter, how they work, and which input carries
them. The engine supplies the magnitude."* Only extend the `maps_to` enum to the
inversion drivers. Also `segment_model`, `understand_symbol.business_model` /
`method_limits`.

### New

1. **`resolve_expectations()`** — the re-solve. Takes nothing; reads the declared
   position and the recorded notches. On `on_frontier`: the new point, displacement in
   pp and as a fraction of span, the new percentile (labelled), the re-derived segment
   requirement, clipped at κ. On `off_frontier`: the gap in pp and in spans, the
   reachability percentile that licenses it, and the conditional value under our path
   (§2.5). Never a rejection — the enforcement point for "everything you produce is an
   input to a recomputation", not a gatekeeper on what may be said.
2. **`contest_reference_class(dimension, argument, cited_claim_ids)`** — write-only,
   **no read path into the solve**. Captures the genuinely useful signal (the model often
   knows a GICS assignment is wrong) while making per-run cohort override *structurally
   impossible* rather than merely forbidden. Contested assignments applied only if a
   later batch measurement shows they score better universe-wide.
3. **`assert_mechanism(...)`** — the (b) branch, typed separately, rejected without a
   `{observable, threshold, deadline}`.
4. **`decompose_requirement(segment)`** — expose
   `implied_decomposition.decompose_implied_growth` as a tool so the model can ask "what
   does Azure have to do" *at the re-solved point*, rather than reading a static briefing
   block computed at the prior-only point (`quant_briefing.py:1659`).

Net: 11 calls, roughly flat in count. The change is not the count — it is that every call
is now an input to a recomputation.

---

## 6. Coverage — honest absence, with one genuine second engine

Three buckets, three answers. Only one deserves a second headline shape.

**(a) Structurally not FCF-invertible (banks, REITs, insurers).** A real second engine,
not a fallback. The same output shape holds on a sector-appropriate identity — for a
bank, `P/TBV = (ROTE − g)/(CoE − g)`, which inverts cleanly, is one equation in three
unknowns, has the *same* underdetermination and therefore takes the *same* frontier
treatment. `_sector_not_invertible` already names the substitute methods via
`_get_sector_methods`. A Phase 4 item with its own measurement and gate.

**(b) Thin history, non-convergence, or a frontier with <3 points (18 of the 95 that do
produce a kernel).** Honest absence. `abstention.py` already exists, already treats
abstention as a first-class publishable outcome, and already records the trigger for
regret-tracking. Publish *"we cannot state what this price requires, because X"* with the
specific reason. **Do not** fall back to the point without the frontier — exactly the
misrepresentation `_MIN_POINTS` was added to prevent; the module docstring records the
cost of the guard (87 → 74 names) as the price of not doing it.

**(c) No usable segments (76 of 122).** Publish the group requirement and the existing
honest note (`quant_briefing.py:136-139`). Separately, `company_segments` needs a taxonomy
discriminator so operating segments and product lines stop being summed together. **A
gate, not a task:** first measure how many of the 25 names that have segments but fail to
reconcile have a *recoverable* partition once taxonomies are separated. If under ~10, the
repair is not worth its cost and the absence is permanent for those names.

The principle across all three: **a second headline shape is warranted only where a
genuine identity exists to invert.** Everywhere else, absence with a named reason is the
product, not a gap in it.

---

## 7. Sequencing

### How to read this

**Two kinds of measurement, and only one of them blocks.** A measurement costing a day
runs before the thing it gates — Phase 2.1 did, and the K-replicate eval still does. A
measurement costing an earnings season does **not** hold up the build: it gets a
pre-registration written before the build with the bar fixed in advance, and accrues
alongside it. That is how the forward ledger, the theme ledger and the Arm C track
already operate here. The failure mode those exist to prevent is a bar moved after the
data arrives, and a prereg prevents it as well as waiting does. Registered in
`prereg-expectations-forward-ledger-v1-2026-08-28.md`.

**The critical path is short:** `required_path` → frontier positions → typed positions
+ two-row ledger → the LLM re-point. Everything else hangs off it.

**The clock does not start where you would think.** Only **R1** (trigger quality) can
accrue from Phase 1. **R2** (judgment beats prior), **R3** (off-frontier calibration)
and **R4** (reachability licensing) cannot accrue until the two-row ledger and typed
positions exist — they have nothing to write. So **2.5 and 2.6 are on the forward
ledger's critical path, not just the product's**, and every week they slip is a week of
calibration that never compounds. Pull them as early as the dependencies allow.

---

### Phase 0 — hygiene, no user-visible change

- **0.1** ✅ **done — `cf0b5dc0`.** Deleted `expectations_inversion._flag_brief_enabled`
  (read `XE_IMPLIED_BRIEF` default `"0"` against `config.py` and `quant_briefing` both
  `"1"`; uncalled).
- **0.2** Add `kernel_id` to the inversion result and to `implied_expectations`. Make
  `fetch_latest_implied` **recompute** on kernel or spot mismatch rather than reject (per
  the recorded freshness-guard trap: *"the freshness guard was guaranteeing a staler price
  than the one it rejected"*). **Log the mismatch rate before adding the guard**, so the
  size of what is live today is known rather than silently fixed.
- **0.3** Make the frontier measurement script emit the full `kernel_config` (6 fields),
  not 4 — `exit_mult_scale_global` is the field whose 1.0-vs-0.7 divergence caused the
  incident and the artifact omits it.
- **0.4** ⚠️ **partly done — `cf0b5dc0`.** Scenario odds now render as counts
  (`46 in 100`), closing the measured AMZN/AAPL/MSFT cross-category lifts. **Remaining:**
  tag *every* citable figure with a unit and require the prose to carry it
  (`+20.0% vs price`, `19.6% revenue CAGR`), and revisit the exemption clause
  *"Percentages describing the BUSINESS ... are exempt"* — the hole the lifts came through.

### Phase 1 — deterministic foundations (all Track A, no LLM)

- **1.1** **Turn `XE_SCENARIO_TRIGGERS_ENABLED` on.** Not a shadow and not a blocker; fire
  with the ACC bridge live. Every quarter at zero rows is a quarter of calibration that
  does not compound, and a trigger firing on the wrong observable is still a sealed,
  scoreable row. **Starts the R1 clock.**
- **1.2** **Publish `required_path[]`** (year-by-year revenue and margin) from the solve.
  Pure extraction from `implied_price` internals, which computes and discards it today.
  **Prerequisite for §4 and for 2.6.**
- **1.3** **Re-point `scenario_cluster`** from MC quantile slices to frontier positions —
  bear/base/bull become three positions on one frontier at one price (§2.4), not three
  prices. Change `_build_trigger`'s `threshold` semantics from a driver *level* to
  `required_forward_cagr_exceeds_cohort_p{N}` (§4.1). `_DRIVER_META` and the trigger shape
  survive. Gated by the existing `_MIN_POINTS` guard (77/122).
- **1.4** **Put the frontier range in front of users.** Risk #6 — a 17.1pp range may not
  let anyone form a view, and if it does not, most of Phases 2–3 is built on a shape that
  does not work. This is a product measurement, not an engineering one, and it is cheap.
  Do it before the LLM layer is built on top of the shape.

### Phase 2 — the handoff, ship-dark

- **2.1** ✅ **RETURNED, then CORRECTED** — `phase21-authored-vs-frontier-result-2026-08-28.md`,
  superseded on the headline by `corrected-parity-rerun-2026-08-29.md`. The original run
  priced on a kernel missing all seven DCF v2 flags. Under corrected parity **31/40 (78%)**
  are price-consistent, not 63%, and the off-frontier rate is **22%, not 37%**. The misses
  remain directional (7 below the range against 2 above), which is what §2.4a rests on, but
  "concentrated where the frontier is narrow" is **REFUTED** — 11.1pp for hits against
  10.4pp for misses. The migration stands either way.
- **2.2** Build the **`ExpectationsCard` serializer** (§2.1) — read-only, flag-gated, zero
  surface change. Carries `card_id`, `kernel_id`, `cohort_snapshot_id`, the frontier with
  `frozen:{lam,T}` stated, the prior-only point and its percentiles, `required_path` from
  1.2, and the `claims[]` licensed by `claim_typer`.
- **2.3** Add **`position: on_frontier | off_frontier`** to the response schema (§2.2),
  with the `disagreement` block required when `off_frontier` is declared. Declared, never
  inferred.
- **2.4** Build **`resolve_expectations`** (§2.3): apply notches via
  `forecast_aggregator._apply_posterior_to_prior`, re-solve against the same spot, and
  report `displacement_frac_of_span` **always**. Clip at κ = 0.5 on `on_frontier` only;
  **never clip and never reject `off_frontier`** — the magnitude is the claim (§3.2).
- **2.5** Build the **disagreement price** (§2.5): `implied_price(ctx, our_drivers)`,
  published as a conditional. An `on_frontier` run emits no price by construction, and
  that absence is informative.
- **2.6** **Two rows per run in `assumption_ledger`** (§3.3) — the authored point and the
  prior-only point — and publish the universe **off-frontier rate** as a standing
  diagnostic. **Starts the R2/R3/R4 clocks.** Cheapest item on this list and the one with
  the longest lead time on its payoff; do not let it sit behind 2.4.
- **2.7 ✅ RAN 2026-08-29 — passed as written, and the metric was wrong.**
  `gate27-judgement-variance-result-2026-08-29.md`. 24 calls, 4 symbols, K=6. All four
  passed the pre-registered bar; that bar measured dispersion *after* the κ clip, which
  bound 6/6 on MSFT and 4/6 on AVGO and suppresses the figure by construction. Pre-clip,
  AVGO fails at 0.699. The recorded result stands unedited.
- **2.7-RC ✅ root cause established** —
  `gate27-root-cause-harness-not-ordering-2026-08-29.md`. Not ordering: the harness asked
  for a calibrated magnitude, against provenance-tiered evidence, with no feedback, in a
  partly-inert range. **2.7b and 2.7c are SUPERSEDED, not run** — they would measure the
  wrong thing more precisely.
- **2.8 Rebuild the layer to the §2.2a contract.** Direction + mechanism; the engine sizes
  the step (§2.2b); relevance-gated evidence (§2.2c). Deterministic parts first — the gate
  can only be re-run against a harness worth gating.
- **2.9 GATE (replaces 2.7b/2.7c).** Re-run the variance eval against the rebuilt layer.
  Bars registered before the run:
  - **direction stability** — no driver reverses sign across replicates of identical
    evidence, on any symbol. AVGO reversed on 4/4 drivers under the old harness; this is
    the metric that actually failed, and it needs no clip to interpret.
  - **dispersion measured PRE-CLIP**, < 0.5 × span on ≥ 3 of 4 symbols, n ≥ 10.
  - **order invariance** — |bull-order mean − bear-order mean| < 0.25 × span.
  If direction stability fails again, the layer is not a judgement source: ship Track A
  alone, which §3.3 already names as an acceptable outcome and which Phases 0–1 have
  already made shippable. Sets κ if it passes.

### Phase 3 — surface change (**this moves published numbers**)

- **3.1** Replace the headline, per position kind: `on_frontier` leads with the required
  path and its percentile; `off_frontier` leads with the gap. Requires a dual-write
  period. **Critically:** `view` is sealed at publish by `verdict_outcomes`, scored by
  `backtest_conviction` / `eval_external_validation`, and filtered on by
  `portfolio_strategy` (lines 518, 705, 1233). A definitional change **silently mixes two
  populations** in `outcomes_by_view`. Add `view_basis: 'expected_price' | 'required_path'`,
  version it, never overwrite — or the calibration record stops compounding, which is the
  north star.
- **3.2** Tool surface migration. Highest blast radius in the system — 12 required calls,
  reconciler-enforced, tests assert the sequence. **One atomic change together with its
  tests.** The unenforced pair (`submit_valuation_scorecard`,
  `reconcile_scenario_methods`) goes first and separately, at much lower risk.
  `run_scenario_stress` has a live UI consumer (`checklist_json.stress_summary` →
  Valuation tab) — grep the frontend before cutting.

### Phase 4 — coverage

- **4.1** Residual-income / NAV inversion for financials (§6a) — own measurement, own
  gate, own frontier.
- **4.2** Segment taxonomy repair, **gated** on the recoverable-partition count (§6c): if
  under ~10 of the 25 non-reconciling names are recoverable, the absence is permanent and
  the repair is not worth its cost.

### Phase 5 — causal priors, deliberately last

`real_economy_map`, `value_chain_taxonomy`, `supply_chain_edges` (172 Haiku-extracted
rows, gated off) connect **only** as `assert_mechanism` falsifier sources. Do not connect
them to the growth or margin prior until the mapping is measured on a PIT grid against a
pre-registered bar. `regime_conditioner` v1 failed exactly that bar; that is the local
base rate.

### Phase 6 — the forward ledger (runs in parallel, resolves later)

Sealed in `prereg-expectations-forward-ledger-v1-2026-08-28.md` before the build. Holds
up nothing.

| Claim | Clock starts | Bar |
|---|---|---|
| **R1** trigger quality — business observable vs `price_return` | **1.1** | ≥60% business observables |
| **R2** judgment beats prior — authored vs prior-only point on realised fundamentals | **2.6** | beat the naive seat, n≥30, p≤0.10 paired bootstrap |
| **R3** off-frontier calibration — when we said unreachable, was it | **2.6** | >50% at n≥25 |
| **R4** reachability licensing — does the burden-flip hold | after R3 | ≥15pp hit-rate gap, n≥40 |

R2 and R3 are free once 2.6 lands: the prior-only point **is** the naive seat, and
`forecast_aggregator._fetch_cell_skill` / `_seat_weight` already score against it.

---

### Next actions (v1.3 — supersedes the three below, which are done)

Scoped to the eight "See it live" symbols (`/demo` -> `demo_seeder.TEMPLATES
["tech_heavy"]`: AAPL MSFT NVDA GOOGL META AMZN TSM AVGO), so the shape can be
judged by hand before it is run at scale.

1. **U1 — one entry point.** `run_symbol_expectations(symbol)`: inversion ->
   claim typing -> narration -> falsifier triggers, in that order, no Lead
   Analyst. Called on user-triggered analysis and by manual batch. Fixes the
   measured defect that a user-triggered run writes a narration and zero
   triggers.
2. **U2 — the feasibility statement.** The percentile exists
   (`required_growth_pctile`, AVGO = 0.95) and nothing renders a judgement from
   it. Publish the §2.4a burden flip: at p95+ reachability carries the burden, at
   p40-p55 the disagreement does. This is the "we believe that is feasible or
   not, because" half of the product sentence.
3. **U3 — the gap, from the user's number.** Re-point the `off_frontier` branch
   from the authored scenario bundle to `SymbolPage.yourView`. Retire the
   ledger-sourced path for the Brief; it stays in the ledger for the forward
   claims, which is what it was built for.
4. **U4 — demote the hero.** `view`, `conviction`, `target_range` and upside come
   off the lead. `view` is retained in the record for measurement (§8) and
   `view_basis` versions its meaning; it stops being the headline.

5. **U5 — the cohort-relative margin band. CLOSED 2026-08-30.**
   `_MSTAR_LO/_MSTAR_HI` and `_BOUNDS["mstar"]` now come from the company's own
   `margin_delta` cohort, anchored on today's margin; the frontier grid is
   placed at that cohort's p10..p90 and every point carries its percentile, so
   the margin leg is scored rather than merely varied. The workaround
   (`margin_offsets_for`'s starved-grid reflection) is retained and now scoped
   to the fallback path, which is the only place it can still be reached — a
   grid with no reference class behind it. Result, measurement and the two
   deliberate asymmetries (band p5..p95 vs grid p10..p90; clamp-not-drop at the
   band edge) are in the v1.3 → v1.4 note above; numbers in
   `services/api/docs/forecasting/artifacts/xe_cohort_margin_band_2026-08-30.json`.

R1 does not start until U1 ships: the trigger writer lives in
`expectations_pipeline`'s persist path and nothing user-facing calls it.

### Next three actions (v1.2 — COMPLETE, retained for the record)

1. **1.2 — publish `required_path[]`.** Deterministic, self-contained, unblocks §4 and
   2.6. Nothing else in the plan is this cheap or this load-bearing.
2. **1.1 — turn the triggers on.** One flag, starts the only clock that can start today.
3. **2.6 — two-row ledger + off-frontier rate.** Small, and it starts three of the four
   forward clocks. Everything else can queue behind 2.2–2.4; this should not.

1.4 (put the range in front of users) runs alongside and is the one item that could
invalidate the shape the rest is built on — so it is worth doing early even though
nothing technically depends on it.

---

## 8. What gets retired

- `_flag_brief_enabled` (dead, divergent default) — **done**
- `submit_valuation_scorecard`, `reconcile_scenario_methods` (unenforced; serve the
  retired verdict and the retired blend)
- `run_scenario_valuation` ×3, `run_scenario_stress` (the latter has a live UI consumer —
  surface change)
- The seven authored numeric fields on `propose_scenarios`
- `_SCENARIO_GROWTH_DEVIATION_CAP` / `_SCENARIO_MARGIN_DEVIATION_CAP`
- `valuation_method_weights` and remaining blend plumbing (verify consumers first)
- `finalize_report`'s target / probability / expected-price / risk-reward fields

Retained deliberately: `view` (load-bearing for measurement, demoted on the surface),
`methods_vs_price`, `submit_narrative_sensitivity`, `abstention`, the whole
seat/claim/notch stack.

---

## 9. Top risks, each with an early detector

| # | Risk | Detect |
|---|---|---|
| 1 | **The re-solve is ceremony.** Notches are small; the authored point never leaves the prior point; the LLM layer is theatre. | Publish `displacement_frac_of_span` and `position` per run. Alarm if the `on_frontier` universe median < 0.05 (ceremony) or ≥ κ (clip binding on most runs). |
| 1c | **The layer is stable only where it is not needed.** Measured: KO's `g0` held at −4 across six replicates while AVGO reversed on all four drivers. General knowledge yields consistency, real analysis yields noise, and a pooled dispersion figure averages the two into a pass. | Report stability PER SYMBOL and per driver, never pooled. ⚠️ **The narrow-frontier justification is withdrawn**: Phase 2.1's miss concentration was an artifact of the wrong DCF kernel (hits 11.1pp vs misses 10.4pp under corrected parity — no concentration), and 2.9's was measured on the same kernel, so it is unverified. See `corrected-parity-rerun-2026-08-29.md`. |
| 1b | **Off-frontier becomes the lazy default** — every disagreement is published unbounded, so the layer drifts into always disagreeing and the frontier stops constraining anything. | Universe off-frontier rate as a standing diagnostic (§3.3). Phase 2.1 measured 37% under the current architecture; a move toward 0% or toward 100% is the alarm, and R3/R4 arbitrate whether the rate is earned. |
| 2 | **Percentile laundering.** A mechanism notch moves the point, the percentile follows, judgment ships with measurement's warranty. | Rendering test: the headline percentile is *always* the prior-only one. Eval greps published prose for `p\d+` without an accompanying basis token. |
| 3 | **Cohort assignment drifts per-run**, and cross-symbol percentiles silently stop being comparable. | `cohort_snapshot_id` on every published percentile; nightly assertion that a publish batch shares one id. Structurally prevented by making `contest_reference_class` write-only. |
| 4 | **Triggers fire on price, not the business.** | Phase 1.1 shadow: fraction of fired triggers with `metric == "price_return"`. Bar stated before looking. |
| 5 | **Stale kernel served as "the current price implies".** Live today. | Log `kernel_id` mismatch rate at read time *before* adding the guard. |
| 6 | **The frontier is honest and unreadable.** A 17.1pp range may not let anyone form a view — in which case Phases 2–3 are built on a shape that does not work. | A product measurement, not an engineering one. Put the range in front of users in Phase 1, before building the LLM layer on it. |
| 7 | **The sigma bound is inverted** — thin cohorts have wide sigma, so a notch moves the point furthest where we know least. | Correlate \|Δcagr\| against cohort `n` across the universe. Negative correlation ⇒ the bound is backwards and must be re-expressed purely in span units. |
| 8 | **Deleting `run_scenario_stress` breaks a live panel.** | Named consumer: `checklist_json.stress_summary` → Valuation tab. Grep the frontend before cutting. |
| 9 | **`view` redefinition mixes two populations** in the sealed outcome record, breaking the compounding calibration record — the north star. | `view_basis` column, versioned, never overwritten. Assert in `verdict_outcomes` that aggregations group by it. |

---

## 10. Where the evidence is thin

- **Runtime claims are carried, not re-measured here.** Artifact numbers were recomputed;
  sensitivity numbers were not.
- ✅ **Resolved.** Historical authored growth rates: 63% price-consistent, 37% off the
  frontier and structured (Phase 2.1). This is now the evidence base for §2.4a rather
  than an open question — but n = 46 rows over 25 symbols, on the invertible subset only,
  and `cagr_range` is a 1-D slice with `lam`/`T` frozen, so **63% is a lower bound on
  membership**.
- **Whether regime-conditioning improves the prior is unmeasured**, and conditioning finer
  shrinks an already-`low_confidence` n. Gate, not step.
- **Whether the frontier is *readable* is unmeasured** and is not an engineering question.
  If a range does not let a user form a view, the output shape is wrong and most of
  Phases 2–3 is wasted work.
- **κ = 0.5 for the on-frontier clip is a guess.** Set it from the Phase 2.7 dispersion
  measurement, not in advance. It binds on `on_frontier` only and on nothing else.
- **Whether an off-frontier disagreement carries information is unmeasured.** §2.4a is
  built on the argument that it should — the statement has a named counterparty and a
  stated gap — but R3 is what decides it, and the bar (>50% at n≥25) is already sealed.

---

## 11. Summary

The honest machinery is already built — seats, claim tiers, notch validators, abstention,
the assumption ledger, the falsifier watcher, the ACC bridge. The frontier is already
correct and already conservative. What is missing is not analysis: it is that **Track B
never adopted the pattern Track A already proved**, and that **one flag has kept
`scenario_triggers` at zero rows since July**.

And the sharpest thing the product can say, it is already saying 37% of the time
without noticing: *we do not believe this price is reachable, by this much.* Today that
comes out as a DCF number. The whole of §2.4a is just letting it come out as itself.
