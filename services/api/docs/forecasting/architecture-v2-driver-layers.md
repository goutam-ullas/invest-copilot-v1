# Architecture v2 — driver layers

**2026-08-20 · branch `claude/integration-2026-08-20` · design document, no code changed.**

Supersedes §10 of `track-driver-coverage-review-v1.md`. That section listed six fixes — add a
field, wire a consumer, fix a contract. Every one of them was a patch on a structure that has
no place to put them. This document changes the structure.

---

## 1. Why patches keep happening

The stack has exactly two slots a new idea can occupy: **a term in the cross-sectional score**,
or **a pod in the book**. Everything must become one or the other.

Tier 1, Tier 3 and Tier 4 fit neither. So they take one of two exits:

- **Rejected as pods for duplicating the book.** Credit-spread, breakeven-inflation and
  curvature were all rejected at `corr_book` 0.35–0.47 — correlation to the *combined book*,
  not to each other. (An earlier draft misread these as pairwise correlations among the
  admitted T1 pods and concluded T1 was "one bet, four views." Measured, those five books run
  mean |rho| **0.083** — decorrelated. The crowding claim is withdrawn; the rejections stand,
  since `corr_book` is the correct bar for a pod.)
- **Built with nowhere to land.** The Dalio Phase 0 spine ingested auction bidder shares, SOMA,
  `WALCL`, MTS and COFER with correct `published_at` lags, and nothing reads any of it.

The decisive observation is that **the same driver, in a different slot, gets the opposite
verdict**:

| Tier 1, as a cross-sectional tilt | Tier 1, as an exposure state |
|---|---|
| `layer_a` raw IC **−0.031** | `mvf_mo` overlay: ann vol **−23%** |
| credit-level equity ICs **dead post-2013** (verify ≈0.00) | maxDD **−23.0% → −17.6%** |
| three rates books rejected on `corr_book` | 2022 window **+0.65pp**, calm drag **improved** |

Same driver. Opposite result. The difference is architectural, not empirical. The rejections
were never about the drivers — they were about the slot.

## 2. The gate result that reshapes this design

`result-af-sector-confound-2026-08-20.md`, run before writing this:

| signal | raw | SIC-neutral | FMP-neutral (the kernel's own partition) |
|---|---:|---:|---:|
| `sig_ev_div` (af) | 0.0924 | 0.0597 | **−0.0055** |
| `sig_base` (holistic) | 0.0550 | 0.0526 | 0.0604 |

The one measured orthogonal alpha in the program is substantially an artifact of the kernel's
sector bookkeeping — confirmed at adequate power under a preregistered gate. The mechanism is the
kernel's missing discount-rate channel: it can place a valuation premium only in revenue `g0`,
so Tier-1 effects are misattributed into Tier-2 growth, and because sectors differ in duration
the misattribution is sector-shaped. af is that bar minus an LLM forecast, repriced through the
same bar, so it inherits the shape.

**The Tier-1 gap is not merely missing coverage. It is manufacturing a false alpha signal.**
That moves the kernel repair from "item 6" to a precondition, and it is why this is a redesign
rather than a wiring change.

## 3. The three layers

Layers are defined by **where in the pipeline a driver acts**, not by what it is about. A
driver that scales total exposure and a driver that ranks names are different machines and must
not share a slot.

### Layer 1 — EXPOSURE. *How much risk to hold.*
**Drivers:** T1 discount rate, T3 liquidity, T6 shocks.
**Output:** gross, net, and hedge sizing. No cross-sectional content whatsoever.
**Bar:** risk reduction and crisis coverage. Under `role='hedge'` there is no Sharpe bar — which
is precisely what makes T1/T3 testable here and untestable as pods.
**Reuses:** `macro_cycle_state` (STDC/LTDC/MP/fiscal), the `mvf_mo` overlay, `tailhedge_pod`,
`pod_admission` hedge role, and — finally with a consumer — the Dalio T3 spine.
**Admits, re-slotted:** the three rejected rates books enter here as *states*, where the
`corr_book` bar that killed them does not apply.

### Layer 2 — COMPOSITION. *What to hold, relative to what.*
**Drivers:** T2 expressed as **surprise** (gap-to-priced), conditioned by T4.
**Output:** cross-sectional weights.
**Bar:** **sector-neutral** incremental IC over the QV spine, with a random control that reads
null. Both halves of that bar are new and both are load-bearing.
**Reuses:** `expectations_inversion` as the "what is priced" bar (after repair),
`assumption_formation` as the forecast, `qv_pod` **demoted** from return engine to prior and
control.
**Status after the gate (updated post-G0, `result-af-sector-confound-confirm-v1.md`):** the
confound is confirmed at adequate power, but is **narrower than the pilot claimed** — af's edge
is aligned with the *kernel's own sector partition*, not with economic sector. Demeaning by the
taxonomy the kernel branches on destroys it (−0.0055); demeaning by an independent one takes
about a third (0.0597). af is therefore not clean orthogonal alpha, but neither is it dead.
`sig_base` is unmoved by either treatment and is the better-supported candidate. Neither ships
until the kernel is repaired and a sector-neutral bar is cleared on a second cohort.

### Layer 3 — CLAIM. *What we say, and when it gets scored.*
**Output:** every published number carries a horizon, a band scaled to that name's vol and that
horizon, and a scoring date fixed at publication.
**Reuses:** `forward_ledger`, verdict sealing, `conviction_calibrator`,
`consensus_independence`, `design_power`.
**Fixes structurally:** undated 5y-DCF/NTM/12m target blends, the fixed ±5% NEUTRAL band, and
the `la_view_derivation` incoherence — all three are the same defect, a claim with no contract.

### Cross-cutting — the governance spine
`pod_admission`, `deflated_sharpe`, `design_power`, `kernel_fingerprint`, `effective_config`,
`book_registry`. **Unchanged and reused wholesale.** It gains two dimensions — `driver` (T1–T7)
and `layer` (1–3) — so admission can test *coverage* as well as redundancy, and so a candidate
is routed to the bar that fits its slot instead of the one bar that exists.

## 4. Reuse map

Nothing below is rewritten. Everything is re-slotted, repaired, or demoted.

| Existing | Layer | Change |
|---|---|---|
| `macro_cycle_state`, Dalio spine | 1 | **Gains a consumer.** Needs an `accepted` writer — nothing writes it today, so the sanctioned path is empty by construction |
| `mvf_mo` overlay | 1 | Becomes the layer's spine; takes T3 series as additional states |
| `tailhedge_pod`, VIXM | 1 | Unchanged; scored on covered crises, never full-sample maxDD (the A.2.2 error) |
| credit / breakeven / curvature | 1 | **Re-slotted from pod to state.** No `corr_book` bar in this role |
| `expectations_inversion` | 2 | **Repair first:** add the discount-rate channel so premium stops landing in `g0` |
| `assumption_formation` | 2 | Kept as the forecast; af demoted, `sig_base` promoted to candidate |
| `qv_pod` / `screener` | 2 | **Demoted** from return engine to prior + control. alpha 0.29%/yr at t 0.30 |
| Lead Analyst | 2 | **Authors inputs, not verdicts** — `g_base`/`g_bull`/`g_bear`/`terminal_margin`, which `assumption_formation` already consumes. LA and af become one engine, not two |
| `forward_ledger`, sealing, `design_power` | 3 | Unchanged, reused |
| `pod_admission`, `book_registry` | spine | Add `driver` + `layer`; route candidates to the matching bar |

The LA row is the largest simplification available: the 23-tool pipeline and the assumption
packet are the same function with different output contracts, and the measurement says the
input-authoring contract is the one that works (verdicts: 51.8% vs benchmark, 0.00% excess).

## 5. Build sequence

Each step has a gate that can stop the next one.

**G0 — confirm the sector confound, preregistered.** PIT sector from `pit_ticker_reference`, a
cohort outside 2024-25, bar declared first. *Free.* If af survives, §2 is wrong and Layer 2
keeps its engine.

**S1 — `driver` + `layer` on the registry, and the coverage readout.** **BUILT** —
`app/evals/driver_map.py`, 15 tests. Its first run on real data *refuted* this document's own
T1 crowding claim and confirmed T3/T5/T7 empty. Worth noting the readout's demonstrated value
was falsifying a coverage claim, not confirming one.

**S2 — Layer 1 first, because it holds the measured wins.** Re-slot the three rates books as
states; wire the T3 series (auction bidder shares first — a direct read on duration demand).
Gate: leave-one-out risk reduction on the whole portfolio, on **covered** crisis windows only.

**S3 — repair the kernel's discount-rate channel.** Precondition for any Layer 2 work and for
the product's fair values. **Owned by the B.4.1 session, not by this track.**

*Updated 2026-08-20 after their measurement.* An earlier draft of this plan suggested the
existing gated-off channels `#3` (`quality_wacc_compression`) and `#2b`
(`quality_exit_premium`) might be mis-graded, since they were judged on level and nobody had
measured their sector dispersion. **Measured, and that lead is closed.** They move dispersion
the *wrong* way (14.7 → 14.9pp) and the reason is structural: `#2b` returns 1.0 outside
{Consumer Staples, Consumer Defensive, Utilities}, and `#3`'s beta leg is zero for any β ≥ 1.
Neither can reach Industrials, Healthcare or Technology — which is where the dispersion lives.
The original grading was right.

**So S3 is not a flag flip.** The discount-rate channel has to be built for exactly the
growth and cyclical population the existing channels exclude.

**Gate:** criterion (b) is **RETIRED** as of 2026-08-21 — the statistic is not
distinguishable from its own permutation null at n=85/9 sectors (observed 0.141, null p95
0.181, p=0.161), so it cannot adjudicate a channel. See
`result-b41-criterion-b-retired-2026-08-21.md`. A replacement must be a per-name
attribution observable with power computed before the bar is set. The underlying defect is
unaffected: it rests on the code structure and on the af orth-IC measurement, not on this
statistic. Superseded text: criterion (b), the between-sector component of implied-CAGR dispersion — with a
floor, because dispersion alone is gameable by flattening the bar. See
`note-gate-a-not-evaluable-2026-08-20.md`. Gate (a) is deferred to a forward cohort: the LLM
driver packets were never persisted, so no stored af signal can be recomputed under a repaired
kernel. Drivers are now persisted going forward (B.4.1 session, `6c40cdfc`).

**S4 — Layer 2 candidate on the repaired kernel**, bar = sector-neutral incremental IC with a
null-reading random control. Gate: clears on a cohort outside 2024-25 at declared power.

**S5 — Layer 3 claim contract.** Independent of S2–S4 and can run in parallel; it is the
product-facing half and needs no alpha to be worth shipping.

## 6. What this design gives up

- **Cross-sectional stock selection as the return engine.** IC 0.0376, alpha t 0.30, and the
  one apparent exception was a sector bet. Layer 2 is now a *candidate* layer that must earn
  its way in, not the centre of the system.
- **The pod book as an alpha source.** 0 of 9 clear admission. They are Layer 1 instruments and
  are graded as risk reduction, which is what they measurably deliver.
- **Full-sample maxDD as a hedge metric** — the A.2.2 error. Insurance is scored on the crises
  the instrument actually lived through; `tail_risk.stress_pnl` already refuses uncovered
  windows.

## 7. What it does not claim

No new empirical result beyond the G0 diagnostic. That Layer 1 will pay more than Layer 2 is a
hypothesis supported by existing measurements (`mvf_mo`, VIXM) but not tested as an
architecture. Both N3 and arm C were killed at ~30% power and are open questions, not closed
ones — re-registering them at achievable bars belongs in S1's routing work, not in a new track.
