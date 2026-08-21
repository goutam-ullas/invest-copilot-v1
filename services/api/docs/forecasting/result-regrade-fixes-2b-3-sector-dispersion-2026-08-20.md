# Re-grade of fixes #2b and #3 against sector dispersion — the lead does not pan out

*2026-08-20 · B.4.1 task 23 · deterministic, zero LLM spend · 98 symbols × 4 configs*

## Why this ran

Both channels exist gated OFF and were graded *"marginal refinements chasing a
partly-legitimate residual"* on **level** grounds (#3 moves KO ~1pp). Their effect on
**sector dispersion** — the thing that makes the kernel manufacture a sector-shaped false
alpha — had never been measured. If #3 (the discount-rate channel) closed dispersion, much of
B.4.1 would already be built and merely mis-graded.

## An error found first, which nearly produced a right answer for a wrong reason

The first run passed `apply_fix` at its **default False**. Every fix is behind a deliberate
two-key gate — `apply_fix` **AND** the `XE_INVERSION_*` flag — so all four configs returned
byte-identical output: **0 of 88 names moved**.

That would have been reported as *"the fixes are completely inert"*. The conclusion would have
been directionally close and the reasoning entirely wrong: the switch was never connected.

Both keys are now sabotage-tested before the run, using channels known to be live in prod:

| | KO implied 5y CAGR |
|---|---:|
| `apply_fix=False` | 23.69% |
| key 1 on (#1 + #2) | 21.58% |
| key 2 on (+#2b + #3) | 18.84% |

WACC compresses as designed (KO 8.20% → 7.61%, PG 8.64% → 8.14%, CEG 11.58% → 11.08%).

## Result — dispersion moves the WRONG WAY

Mean implied 5y CAGR by sector, baseline `A` = fixes #1 + #2 (the configuration the recorded
dispersion was measured under, and the one #2b requires):

| sector | n | A | B (+#2b) | C (+#3) | D (both) |
|---|---:|---:|---:|---:|---:|
| Technology | 20 | 21.7 | 21.7 | 21.7 | 21.7 |
| Basic Materials | 6 | 16.5 | 16.5 | 16.5 | 16.5 |
| Healthcare | 11 | 13.3 | 13.3 | 13.3 | 13.3 |
| Industrials | 18 | 13.2 | 13.2 | 13.2 | 13.2 |
| Energy | 5 | 11.9 | 11.9 | 11.9 | 11.9 |
| Communication Services | 6 | 11.1 | 11.1 | 11.1 | 11.1 |
| Consumer Cyclical | 16 | 10.1 | 10.1 | 10.1 | 10.1 |
| **Consumer Defensive** | 7 | **10.1** | 9.3 | 9.5 | **8.8** |
| **Utilities** | 5 | **7.0** | 6.8 | 6.9 | **6.8** |

| config | spread (pp) | sd (pp) | n moved |
|---|---:|---:|---:|
| A base | **14.7** | 4.02 | 0 |
| B +#2b | 14.9 | 4.11 | 5 |
| C +#3 | 14.8 | 4.08 | 6 |
| **D both** | **14.9** | **4.17** | 6 |

**Criterion (b) fails.** Dispersion widens 14.7 → 14.9pp and the sd of sector means rises
4.02 → 4.17.

**The mechanism is obvious once seen: both channels act on the wrong tail.** Only 6 of 94
names move — KO, PEP, PG, WMT (Consumer Defensive), CEG (Utilities), COST (Consumer Cyclical)
— and those sectors already sit at the **bottom** of the implied-CAGR range. Pushing them
down further widens the gap to Technology at the top.

The gates make this structural, not incidental: #2b returns 1.0 unless the sector is in
`{Consumer Staples, Consumer Defensive, Utilities}`; #3's beta leg is zero for any β ≥ 1 and
requires trailing growth < 10% with ROIC > 10%. **Neither channel can reach Industrials,
Healthcare or Technology**, which is where the dispersion lives.

## Consequence

**The lead is closed.** #2b and #3 were graded correctly. They are not mis-graded marginal
fixes that happen to fix dispersion — against criterion (b) they are mildly counterproductive.

This confirms rather than overturns the recorded conclusion that *"the residual needs a NEW
channel, not a flag flip"*. B.4.1 requires a channel that can place a valuation premium
somewhere other than revenue `g0` for **growth and cyclical** names — the population these two
deliberately exclude.

## Criterion (b) must be pinned to a quantity

As written it says *"sector dispersion of the implied bar shrinks from the current −46% ..
+28% spread"*. Those two figures are **fair-value gaps**, not implied bars. Measured directly,
implied-CAGR dispersion at baseline is **14.7pp (Technology 21.7% → Utilities 7.0%)**, a
different quantity on a different scale.

Both are symptoms of the same defect and either is a legitimate endpoint, but the criterion
must name one. Proposed: **implied-CAGR sector-mean spread, baseline 14.7pp**, because it is
what the inversion emits directly and what any new channel modifies without a downstream
engine run in between.
