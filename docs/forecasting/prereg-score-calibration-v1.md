# Pre-registration — does calibrating score → expected return rescue the construction lever?

*2026-08-01 · REGISTERED BEFORE THE RUN · companion to `result-construction-lever-v1.md`*

**Status: nothing changes in the live book on the strength of this document.** `qv_active:v1` remains
the sealed equity signal. The MVO optimiser built in 2B is **not** in production and will not be
unless the bar below is cleared.

---

## 1. What prompted this, and the honesty problem it carries

2B measured that a 2.1–2.5× transfer-coefficient lift produced no Sharpe gain on either book, and
made the alpha-bearing one worse. The decile profile explains it: the score is **not proportional to
expected return** — non-monotone at the top (D7 +0.29% > D8 +0.23% > D9 +0.14%), 88% of the
top-minus-bottom spread concentrated in D0, and D2–D4 statistically indistinguishable from zero.
Maximising TC therefore misallocates by construction.

The mechanistic implication is clear: **map score → expected return before any optimiser sees it.**

**The problem: I found the non-monotonicity by inspecting the full 259-month in-sample profile.**
Every subsequent test on that same panel inherits the contamination. Walk-forward fitting reduces it
— the calibrator at anchor *t* sees only anchors < *t* — but it does **not** eliminate it, because
the *decision to build a calibrator at all* was made after seeing the whole-sample shape. There is no
clean hold-out on this panel. The only genuinely independent arbitration is forward, and that clock
has not started.

This document therefore states the bar in advance, so that a marginal result cannot be talked into
being a win after the fact.

## 2. What is already established vs what is being tested

**Established:**
- The decile profile's shape, measured over 259 anchors, rank IC 0.0376 at t = 7.91.
- Raising TC does not raise Sharpe on this stack (both books, `result-construction-lever-v1.md`).
- The harness reproduces the sealed book via an independent code path (+1.78%/yr, t 2.88 vs sealed
  +1.55%/yr, t 2.87), so the measurement instrument itself is not in question.

**NOT established, and what this must decide:**
- Whether a walk-forward calibration beats the raw score as an alpha input.
- Whether any calibrated construction beats the **production tercile sort**, which is the only
  baseline that matters — beating raw-score MVO is not a result, since raw-score MVO already lost.
- Whether the improvement, if any, survives being the *third* construction specification tried.

## 3. Pre-registered design

**Calibrator.** At each anchor, within-sector score decile → mean excess forward return, computed on
an **expanding window of anchors strictly prior** (`date < anchor`, never `<=`). Minimum 36 prior
anchors before the calibrator is used at all; anchors before that fall back to the raw score.
Thin-bin shrinkage toward the pooled cross-sectional fit, weighted by bin sample size. No parameter
of this calibrator is chosen by looking at its own out-of-sample result.

**Arms** (all on identical anchors, cells, costs, borrow, HTB exclusions, gross):

| arm | alpha | construction |
|---|---|---|
| A — baseline | raw z | within-sector tercile (**production**) |
| B — 2B result | raw z | MVO θ=1 |
| C — calibrated proportional | calibrated Ê[r] | proportional-to-alpha |
| D — calibrated MVO | calibrated Ê[r] | MVO θ=1 |

**PRIMARY test.** Long-only **ACTIVE** Sharpe (vs the sector-matched benchmark), arm D vs arm A.
Long-only active is the only book with surviving alpha, so it is the only place a construction change
can legitimately be judged. The L/S book is reported as a secondary but **cannot** carry the decision:
it is a null (t = +0.79), and TC × 0 = 0.

**PRE-DECLARED PASS BAR.** Arm D must clear **all three**:
1. Paired-bootstrap `P(Sharpe_D > Sharpe_A) ≥ 0.90` (5,000 resamples, monthly pairs);
2. Max drawdown no worse than **1.5×** arm A's (2B's MVO failed on exactly this — 3× the drawdown
   while raw return rose, which is how a "win" on return alone would mislead);
3. Deflated Sharpe probability ≥ **0.95** at `n_trials = 4` (arms A–D), per `deflated_sharpe.py`.

**PRE-DECLARED KILL.** If arm D misses any of the three, **the construction lever is declared dead**:
MVO stays out of production, `qv_active:v1` stands unchanged, and Phase 2C/2D resume as originally
sequenced. A near-miss is a miss — no re-specification of the calibrator to clear the bar, because
that is precisely the search this pre-registration exists to price.

**Multiplicity.** This is construction specification #3 and #4 on this panel. `n_trials = 4` is
recorded now and is not revised downward later.

## 4. What would make me distrust a PASS

Stated in advance so it is not rationalised away afterwards:

- **A pass driven by the L/S book.** That book is a null; a Sharpe gain there is noise being
  reweighted.
- **A pass that is mostly higher raw return at higher risk.** 2B's MVO already did that (+1.34%/yr,
  2.3× vol, 3× drawdown). Bar #2 exists to catch it.
- **A pass concentrated in the pre-2009 window**, where the tradeable-universe filter is thinnest and
  `market_price_daily` coverage is known-poor (269 symbols in 2015 → 10,085 in 2025). Sub-period
  attribution will be reported alongside the headline whether or not it is flattering.
- **A calibrator whose fitted shape changes sign across the window** — that would mean it is tracking
  noise, not a stable mapping, regardless of what the aggregate Sharpe says.

## 5. Verification

Guards must be sabotage-tested — the protected behaviour deliberately broken, the guard confirmed to
fail — following the practice adopted in 2A/2B, where **7 of 15 guards initially passed on broken
code** because the fixture never made the constraint binding. Specifically required: a guard that
fails if the calibrator can see its own anchor (lookahead), and a guard that fails if the minimum
prior-anchor floor is removed.
