# Note — gate (a) is not evaluable on the frozen cohort, and why

**2026-08-20 · branch `claude/integration-2026-08-20` · found while answering the kernel
session's SIC-granularity question.** Applies to both formulations of gate (a) — mine
(FMP/SIC convergence) and the kernel session's (af-versus-holistic differential).

## The blocker

Testing whether a kernel repair fixes af requires recomputing
`assumption_signals(j, kernel)` under the new kernel. That needs `j` — the LLM packet
(`g_base`, `g_bull`, `g_bear`, `terminal_margin`, scenario probabilities).

**`j` was never persisted.** In `app/evals/assumption_formation.py`:

- line 760 — `ja = form_assumptions(...)` produces the packet
- line 765 — `asig = assumption_signals(ja, kernel)` consumes it
- lines 766-770 — only the *derived* `sig_*` values are copied into `row`; `ja` is dropped
- lines 807-808 — `keep` persists `sym, anchor, realized, val, qual, sig_base, sig_ev_div,
  sig_base_div, sig_cagr_gap, sig_convexity, sig_rand, _has_af, _has_base`

No raw driver survives. Confirmed on both committed cohorts: `af_def_rows.json.gz` and
`aa_c2_rows.json.gz` carry derived signals only. (A `grep g_base` hit on the artifacts is a
false positive — `"g_base"` is a substring of `"sig_base"`.)

**So every `sig_ev_div` in the frozen cohort is welded to the kernel that produced it**, which
is the seat-side kernel with `apply_fix=False` and all `XE_INVERSION_*` channels off — i.e.
the *unrepaired* one. That is the correct baseline, but it cannot be re-derived.

## Why regenerating is not the answer

Re-running the LLM over the 2024-25 anchors to rebuild packets reintroduces cutoff lookahead,
which this program has already measured rather than assumed: PIT prompting is cosmetic
(PIT∩Oracle Jaccard 0.43-0.54) and leakage scales with capability. An LLM signal regenerated
today over a 2024-25 window is not admissible evidence about a 2024-25 window.

## Consequences

1. **Criterion (b) — sector dispersion of the implied bar — is the only one of the two that is
   evaluable today.** It is computed from the kernel alone and needs no LLM packet. The kernel
   session has already measured it at a 14.7pp implied-CAGR spread.
2. **Gate (a) must be deferred to a forward cohort** where packets are persisted from the
   start. It is not a gate on this repair; it is a gate on the next one.
3. **Cheap fix, high value:** persist the drivers. Adding `g_base`, `g_bull`, `g_bear`,
   `terminal_margin` and the scenario probabilities to the `keep` tuple makes every future
   kernel change testable against the LLM layer at zero marginal cost — the packets are
   already in memory when the row is built. Without it, every kernel change silently
   invalidates every stored LLM signal and there is no way to tell how much.

## Separately — both formulations of gate (a) have a degenerate pass

If the repair drives af's signal toward zero in *every* arm, then:

- the af-versus-holistic differential → 0, and the gate passes;
- the FMP/SIC convergence test → both arms equal, and the gate passes.

Destruction is indistinguishable from repair under either. Both need a floor:

> **af's raw above-null must still exclude zero.** Currently 0.1655, 90% CI [+0.080, +0.244]
> (n=676, anchor-block, seed 17).

Whichever formulation is adopted, the floor is what stops "we broke it" reading as "we fixed
it."


---

## Addendum — criterion (b) needs a floor too, and one leg of the proposed floor is a trap

The B.4.1 session made the symmetric point: with gate (a) deferred, criterion (b) is the only
gate, and it has its own degenerate pass — **flatten the implied bar toward a constant and
dispersion shrinks, so destroying information passes.** Correct, and the same shape as the
degenerate pass in gate (a).

Their proposed floor: (i) cross-sectional sd of implied CAGR must not collapse; (ii) rank
correlation with sell-side consensus growth must not degrade; anchored on the record's median
implied − consensus of **+3.8pp** with **41/86 inside 5pp**.

**Taken, with two amendments.**

### (i) → decompose the dispersion instead of flooring its total

"sd must not collapse" is awkward because a *successful* repair should reduce total dispersion
— that is the whole point. Splitting it removes the ambiguity:

    var(implied CAGR) = between-sector + within-sector

- **between-sector must fall** — that IS criterion (b), stated as a variance component rather
  than a min-max spread;
- **within-sector must be preserved** — that is the floor.

Flattening the bar kills both components, so it fails. And criterion (b) and its floor become
one measurement on one decomposition, computed from the kernel alone with no LLM packet.

### (ii) rank only — the level anchors encode the defect being repaired

Rank correlation with consensus is a legitimate validity check **for the bar specifically**.
The implied bar is an inversion of price — a description of what the market expects — so it
*should* order names similarly to consensus. That is not consensus anchoring.

But the proposed **level** anchors must not be preserved. Median implied − consensus of
**+3.8pp** is the inflation the repair exists to remove; `41/86 inside 5pp` is the same
statistic in another form. Gating on them would gate *against* the repair succeeding. Expect
both to improve — median gap toward 0, count inside 5pp upward — and treat that as evidence
the repair worked, never as a floor to defend.

### The boundary that must not be crossed

**The bar may be validated against consensus. Any signal derived from the bar must not be.**
Those are different objects and the program's `consensus_independence` work is about the
second — the LA already agrees with the street on direction ~90% of the time and sits inside
10% of its number. A validity check on the bar is fine; the same check applied one layer
downstream would institutionalise the anchoring the telemetry exists to detect.
