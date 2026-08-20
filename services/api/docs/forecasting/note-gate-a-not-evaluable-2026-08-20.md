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
