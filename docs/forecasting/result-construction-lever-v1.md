# Result: the construction lever — TC doubled, return did not move

**Status:** NEGATIVE for the plan's central Phase-2 claim. Published as a correction to
`docs/forecasting/path-to-elite-sharpe-v1.md`.
**Date:** 2026-08-01 · **Commits:** `93ed84b1` (risk model), `8dcff3c2` (optimiser), `7384f332` (result)
**Code:** `app/evals/risk_model.py`, `app/evals/mvo.py`,
`scripts/{measure_transfer_coefficient,backtest_mvo_construction,measure_ic_by_decile}.py`

---

## What was claimed

`path-to-elite-sharpe-v1.md` identified construction as **the largest single Sharpe gain available**
without new data:

> tercile sorts + no covariance matrix ⇒ TC ≈ 0.5; MVO against a risk model ⇒ ~0.85, a **1.4–1.8×
> IR multiplier** on every equity book

Both endpoints were **cited from the literature and never measured on this book**. That is the same
mistake-shape this workstream keeps finding, and it is why the first thing built was a measurement
rather than the optimiser.

## What was measured

Two constructions over 259 months (2005-01 … 2026-07), from the **same** `cells` object — same
universe, same vintage, same anchors — with identical treatment of everything that is not
construction: no outcome winsorisation (F2), the same borrow model and hard-to-borrow exclusion (F4),
the same per-instrument cost on Σ|Δw| (F9), and the same gross, so a return difference cannot be a
leverage difference.

### The transfer coefficient did rise, by more than promised

| construction | TC (median) | book vol |
|---|---|---|
| tercile sort (production) | **0.361** | — |
| MVO θ=0 (risk-blind) | 1.000 | 0.161 |
| MVO θ=0.5 | 0.827 | 0.020 |
| MVO θ=1 (full) | **0.664** | 0.014 |

Note both cited endpoints were wrong: the live tercile transfers **less** than the 0.45–0.60 claimed,
and full MVO reaches **less** than the 0.80–0.90 claimed.

### The return did not follow

| L/S book, 259 months | TC | Sharpe | ann return | vol | max DD |
|---|---|---|---|---|---|
| tercile | 0.390 | 0.170 | +0.81% | 4.80% | −19.6% |
| MVO θ=1 | **0.833 (2.14×)** | **0.143** | +0.61% | 4.30% | **−29.2%** |

**Paired difference −0.20%/yr, t = −0.20 — not significant.** Drawdown materially worse.

That book is itself a null (t = +0.79 tercile, +0.66 MVO), so on its own it would be TC × 0 = 0
rather than a refutation. **So the same test was run on the book that DOES have alpha** — the
long-only active book, measured as active return against the same sector-matched benchmark:

| long-only ACTIVE, 259 months | TC | Sharpe | ann return | vol | max DD | t |
|---|---|---|---|---|---|---|
| tercile (production) | 0.324 | **0.620** | +1.78% | 2.87% | −8.3% | +2.88 |
| MVO θ=1 | **0.806 (2.49×)** | **0.472** | +3.12% | 6.61% | **−25.3%** | +2.19 |

Paired difference **+1.34%/yr, t = +1.21 — not significant**. Sharpe difference **−0.148**; a paired
bootstrap (5,000 resamples) gives **P(MVO Sharpe > tercile) = 0.215**. MVO buys raw active return by
taking 2.3× the volatility and 3× the drawdown.

**So the result holds on both books:** a 2.1–2.5× TC lift produced no Sharpe improvement on either,
and on the alpha-bearing book it made Sharpe worse.

**Harness validation.** The reconstructed tercile active book lands at +1.78%/yr, t = +2.88,
maxDD −8.3% against the sealed `qv_active:v1` at +1.55%/yr, t = 2.87, maxDD −7.6% — a different code
path reaching a near-identical answer, which is what licenses trusting the MVO arm beside it.

---

## Why: the score is not proportional to expected return

Mean excess forward return by within-sector score decile, 259 anchors (`measure_ic_by_decile.py`):

| decile | 0 | 1 | 2 | 3 | 4 | 5 | 6 | **7** | 8 | **9** |
|---|---|---|---|---|---|---|---|---|---|---|
| excess/mo | **−1.02%** | −0.16% | +0.04% | −0.01% | +0.04% | +0.20% | +0.26% | **+0.29%** | +0.23% | **+0.14%** |
| t | −4.26 | −1.95 | +0.64 | −0.20 | +0.77 | +3.56 | +3.76 | **+3.92** | +3.26 | **+2.06** |

Rank IC 0.0376, t = 7.91 — real, and tiny.

Three properties, each of which breaks the assumption an optimiser is built on:

1. **NON-MONOTONE at the top: D7 > D8 > D9.** The best-scoring decile is the *weakest* part of the
   long side. MVO puts its heaviest long weight exactly there.
2. **88% of the 1.16% top-minus-bottom spread is D0 alone.** The middle eight deciles reproduce only
   **33.5%** of it, and D2–D4 are indistinguishable from zero — yet proportional weighting funds them.
3. **The alpha is concentrated in the SHORT leg**, precisely the leg that shortability and borrow
   costs already destroyed.

So **"raise TC" was the wrong objective, not a failed one.** TC measures correlation with the
*score*. Maximising it misallocates whenever score and expected return are not proportional — and
here they are not. This also reconciles the surviving long-only book: D7–D9 averages ≈ +0.22%/mo ≈
+2.6%/yr gross, landing near the sealed +1.55% after costs.

---

## What this changes

**The fix is upstream of the optimiser.** Map score → expected return (a calibrated, monotone-safe
transform fitted walk-forward) *before* any construction step sees it. The optimiser is then working
on a quantity it is entitled to assume is proportional to return. The risk model and MVO built here
are not wasted — they are the second half of that pipeline, and the risk model stands on its own as
the first covariance estimate in the stack (factor exposures, marginal risk, tail attribution).

**Explicitly NOT a finding — do not act on it.** D5–D8 averaging above D7–D9 is an **in-sample**
observation across all 259 months. Selecting on it is exactly the selection bias this workstream
exists to fight. It is a hypothesis requiring walk-forward validation.

**Withdrawn same-session:** a first long-only run reported MVO **+9.93%/yr better at t = +2.49**. It
was invalid — the script computed the baseline identically regardless of book type, comparing a
market-neutral L/S tercile against a beta-carrying long-only MVO. The whole difference was equity
beta and the −57.9% max drawdown was 2008. This is the same error already corrected on the public
surface (the `HAIRCUT_ROWS` "market beta ≈ 0 by design" fix), reproduced in new code weeks later.

**Also corrected:** the long-only tercile TC first came out at 0.0192. `transfer_coefficient()`
intersects its two dicts, and the long-only book contained only its HOLDINGS — so TC was being
measured over the top tercile alone, where every weight is equal by construction. Non-held names now
enter at weight zero; the corrected value is 0.324. Returns were never affected (an absent name
contributes zero either way); only the statistic was wrong.

---

## Provenance

Every guard in `tests/test_risk_model.py` (9) and `tests/test_mvo.py` (9) was **sabotage-tested** —
the protected behaviour was deliberately broken and the guard confirmed to fail. Seven passed on
broken code before being rewritten, all for the same reason: the fixture never made the constraint
binding (a name cap 10× slack, a vol target that never bound, a neutrality threshold 3× looser than
the error it was meant to catch). One consequence worth recording: with the vol target slack, an
optimiser with **alpha zeroed out** passed the test that was supposed to prove it transferred alpha.

Two implementation errors found by running on real data rather than by review:

* **λ is inert under a gross constraint.** The MVO direction is `Σ⁻¹α` regardless of λ, so the first
  implementation's λ-bisection against a vol target was turning a knob that cannot move the answer.
  It diverged — vol 0.039 → 0.230 while nominally minimising. Replaced with a closed-form Woodbury
  solve written so `F` is never inverted (the risk model PSD-clips `F`; a zero eigenvalue is
  legitimate output).
* **Cross-sectional factor returns are contaminated:** `f̂ = f + Mε`, so `cov(f̂)` is biased up by
  `M D M'` and charged at full weight to any portfolio aligned with a loading, on top of the diagonal
  idio the same portfolio already pays. ~0.1% of market variance at N=3,000 but `d/8` for a sector
  holding 8 names — worst exactly where a concentrated book sits.

**Environment note:** numpy 2.1.3 on Apple Accelerate emits *spurious* matmul FP warnings (an
all-ones `a @ b` reports "divide by zero"). These are not signal.
