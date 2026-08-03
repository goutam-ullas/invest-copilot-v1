# Pre-registration: does the avoid-side edge survive CONCENTRATION?

*2026-08-03 · written BEFORE the measurement · resolves the gating question in
`~/.claude/plans/ticklish-bouncing-orbit.md` §Layer 2*

## 1. The contradiction this exists to resolve

The framework asserted two things that cannot both be true:

* **(i)** Below ~$1M, capital forces a LOW-BREADTH corner — you can hold tens of names, not thousands.
* **(ii)** This engine's measured skill is on the AVOID side.

But three of the four "we avoid well" findings are **high-breadth** results:

| finding | value | breadth it needs |
|---|---|---|
| 88% of the QV spread is D0 | −1.02%, t −4.26 | a decile of ~3,000 names |
| exclusion book (drop D0) | IR **0.784** vs 0.620, t 3.64 | a full decile |
| NEGATIVE verdicts | 59% vs POSITIVE 43% | medium |
| VIXM improves in the tail | −0.176 → −0.271 | one instrument |

**"Avoid the worst decile" is intrinsically a breadth operation.** You cannot harvest a decile-level
effect by holding 50 names. So either the avoid-edge concentrates, or the small-AUM equity thesis has
no support. This is the gate: everything downstream of it in the plan is conditional on the answer.

## 2. Design

Same cells, anchors, sector-neutrality, winsorization and cost model as the production series
(`qv_pod.rebuild_series`, `QV_SIG='qv'`, `FWD_DAYS=30`, `WINSOR=0.02`, `TERCILE=1/3`, HTB exclusion
on). **259 monthly anchors, 2005-01 → 2026-07.** Only the CONSTRUCTION varies.

Arms, all sector-neutral and net-zero by construction (per-leg truncation then rescale — truncating
by |weight| across both legs breaks neutrality, measured at **+13.2% unhedged**):

| arm | long leg | short leg |
|---|---|---|
| **T** (incumbent) | full top tercile | full bottom tercile |
| **C50** | top 25 by score | bottom 25 |
| **C30** | top 15 | bottom 15 |
| **C20** | top 10 | bottom 10 |
| **S-only** | — | bottom 25 only (isolates the avoid side) |
| **L-only** | top 25 only | — |

Reported per arm: annualised net Sharpe, IC, IR, maxDD, and the **paired** difference vs T with an
anchor-block bootstrap.

## 3. The bar is set by POWER, computed first

The N3 failure is the precedent: a 0.90 gate on an IR difference of ~0.16 needed **~43 years** of
monthly data, so the arm was killed by an unachievable threshold rather than by evidence.

**Procedure, in this order:**
1. Compute the minimum detectable effect (MDE) at 259 anchors, 80% power, α=0.05, via anchor-block
   bootstrap on the incumbent series.
2. **Then** set the decision bar at that MDE.
3. Report the MDE in the result whether or not the arms clear it.

**Committed in advance: if the MDE exceeds the effect size that would make a concentrated book
worth running, the honest verdict is INCONCLUSIVE — not a pass and not a fail.** An underpowered
test that returns "no significant difference" is not evidence of equivalence.

## 4. Predictions, stated before the run

| # | prediction | if the avoid-edge CONCENTRATES | if it is BREADTH-DEPENDENT |
|---|---|---|---|
| P1 | C50 Sharpe vs T | within MDE of T | materially below T |
| P2 | **S-only vs L-only** | **S-only clearly stronger** | both weak; no asymmetry at 25 names |
| P3 | Sharpe as N falls 50→30→20 | roughly flat | monotone decay |

**P2 is the primary endpoint.** It is the direct test: the D0 finding says the information is in the
bottom tail, so a 25-name short leg should carry most of the edge. If it does not, the effect needed
the decile.

## 5. Decision rule, fixed now

* **P2 holds AND C50 within MDE of T** → the avoid-edge concentrates. The small-AUM equity thesis has
  support; proceed to plan items B/C/E.
* **P2 fails OR C50 materially below T** → **the avoid-edge is breadth-dependent.** Record that there
  is **no evidence-backed concentrated equity strategy here below ~$1M**, and stop building toward
  one. The engine would need a different SIGNAL, not a different construction.
* **MDE too wide to separate them** → INCONCLUSIVE; report the MDE and do not proceed on assumption.

**No re-cut on failure.** No alternative N, no alternative horizon, no subgroup. One run, one verdict.

## 6. Stated now so it cannot be claimed later

* This measures CONSTRUCTION only. It cannot rescue a signal that has no alpha; the incumbent tercile
  Sharpe is the ceiling, not a floor.
* In-sample across 2005–2026. It is not a forward result and will not be reported as one.
* Costs are the production cost model. Concentration RAISES per-name turnover cost share, so a
  concentrated arm that ties on gross may still lose on net — net is the reported number.
* A negative result is the expected outcome given §1's reasoning, and is a **finding**: it would
  close the small-AUM equity question honestly rather than leaving it assumed.
