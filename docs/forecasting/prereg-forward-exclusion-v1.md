# Forward registration — E1, the long-only exclusion book

*2026-08-02 · REGISTERED AT THE START OF THE CLOCK · a NEW question, not a continuation of N3*

**This is not a reopening of the N3 kill.** `result-exclusion-book-v1.md` closed the backtest route
and that verdict stands. This opens a **forward track** on an explicit instruction from the user,
under a bar calibrated from measured power rather than chosen and discovered unreachable afterwards.
`qv_active:v1` remains the sealed equity book. Nothing is adopted.

---

## 1. Why this registration is shaped differently from every previous one

Before writing a bar, I measured what any bar could achieve. Bootstrapping forward horizons at the
observed effect size (IR 0.784 vs 0.620; mean monthly active difference **−0.052%**):

| matured anchors | years | `P(IR_E1 > IR_A)` | `P(cumulative diff > 0)` |
|---|---|---|---|
| 24 | 2 | 0.646 | 0.337 |
| 60 | 5 | 0.705 | 0.248 |
| 120 | 10 | 0.759 | 0.173 |
| 180 | 15 | **0.799** | 0.108 |

Two things follow, and both would have been invisible without measuring first.

**(a) Copying arm C's primary metric would have guaranteed failure.** Arm C's registration uses
*cumulative active-return difference > 0*. E1 is **predicted to earn less return** — that is its
hypothesis, confirmed at 0.65× A's active return. So `P(cum diff > 0)` starts at 0.34 and **falls**
toward 0.11 as evidence accumulates. Applying that rule here would have tested E1 against a criterion
its own thesis contradicts, and the failure would have looked like evidence.

**(b) No return-based bar is decidable in a practical horizon.** The IR statistic tops out near 0.80
at fifteen years. A 0.90 threshold is unreachable; 0.70 at five years is a coin flip, because 0.705
*is* the statistic's expected value under the true effect. There is no threshold that is both
powerful against a real effect and specific against a null one, on this effect size.

**So this track does not claim it can prove E1 is better.** It is asymmetric by design: it can
*disprove* E1, and it can *verify the mechanism* — and it says so up front rather than discovering it
at the verdict.

## 2. What this track CAN decide, and on what timescale

| claim | decidable? | why |
|---|---|---|
| turnover ≤ 0.75× A | **YES, ~6 anchors** | near-deterministic property of the construction |
| tracking error ≤ 0.6× A | **YES, ~12 anchors** | structural, low variance |
| position count ≥ 2× A | **YES, immediately** | mechanical |
| max drawdown ≤ A's | partly, ~36 anchors | needs a drawdown to occur |
| IR higher than A | **NO** — not in any practical horizon | see §1(b) |

The mechanism claims are the ones with real information content per unit time, and they are also the
ones that make E1 economically interesting regardless of the return difference: lower turnover and
~2.7× the position count are capacity and cost facts, not statistical ones.

## 3. The pre-declared rules

**Track:** `qv_excl_active:v1` / `qv_excl_lo`, benchmark-relative against the sector-matched universe
(`qv_excl_lo__bench` sealed alongside). Monthly, write-once. Construction FROZEN: exclude within-sector
decile 0, equal-weight D1–D9, then the production name/sector caps.

**MECHANISM VERIFICATION — first read at 12 matured anchors (2028-08).** All three must hold on the
forward series:
1. one-way turnover ≤ 0.75× `qv_active:v1`'s over the same anchors;
2. tracking error ≤ 0.60× `qv_active:v1`'s;
3. mean position count ≥ 2× `qv_active:v1`'s.

**KILL — the track is closed and E1 discarded — on any of:**
* any mechanism check above failing at 12 matured anchors (the structural case is the whole case; if
  it does not hold forward, nothing else about E1 matters);
* cumulative active return **below −2× the backtested gap** (worse than −1.26%/yr vs A) at 24 matured
  anchors — a return shortfall materially larger than predicted means the construction is not
  behaving as measured;
* max drawdown exceeding `qv_active:v1`'s by more than 1.5× at any read.

**There is no ADOPT gate, and that is deliberate.** No forward return criterion on this effect size is
decidable within a practical horizon, so promising one would be theatre. If the mechanism verifies
and nothing kills, the track **continues accruing indefinitely as an uncontaminated record**, available
to be pooled with future evidence or with an eventual out-of-sample panel. Any future decision to
adopt requires a NEW registration stating what changed to make the question decidable — more data, a
different market, or a different statistic.

## 4. Multiplicity — stated now

This is the **third** parallel construction of the same QV signal accruing forward
(`qv_active:v1`, `qv_calib_active:v1`, `qv_excl_active:v1`). Picking the eventual winner is a
selection over three, and forward data does not make selection free — it only makes it uncontaminated.

**Pre-committed comparison rule:** each track is judged **pairwise against the incumbent
`qv_active:v1` only**, never "best of three". A track that beats the incumbent is a candidate; a track
that merely beats its siblings is not. `n_trials` for any future deflated-Sharpe read on this family
is **7** (arms A–D from 2B/2E, E1 and E2 from N3, plus arm C).

## 5. A disclosure about arm C's registration

The same power measurement applies to `prereg-forward-arm-c-v1.md`, whose ADOPT gate requires
`P(Sharpe_C > Sharpe_A) ≥ 0.90` on the forward series alone. **On this evidence that gate is
unreachable** — the statistic does not reach 0.90 at any horizon this program will observe. Arm C's
registration is sealed and is not being edited; this is recorded so that when arm C is read in
2028-08 the ADOPT branch is understood to be unreachable-by-construction rather than a genuine
failure, and so that any decision then is made on the KILL and CONTINUE branches, which remain sound.

## 6. Verification

Guards, sabotage-tested: the seal refuses if the benchmark is not sealed alongside; the construction
excludes exactly decile 0; the book holds materially more names than the tercile book; and the seal
is write-once.
