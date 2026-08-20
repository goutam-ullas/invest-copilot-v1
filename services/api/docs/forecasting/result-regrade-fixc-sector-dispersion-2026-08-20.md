# Fix C re-graded against criterion (b) — fails, and the failure reframes the repair

*2026-08-20 · B.4.1 · deterministic, zero LLM spend · 98 symbols × 3 configs · both keys
sabotage-tested before the run*

## Why fix C was the right thing to test next

#2b and #3 failed because both are gated away from the population carrying the dispersion.
Fix C (`XE_INVERSION_GROWTH_REINVESTMENT`) is **not sector-gated** — it charges growth capital
as `max(0, Δrev) / sales_to_capital` with D&A as the maintenance proxy — so it is inherently
growth-weighted and reaches Technology, Healthcare and Industrials directly. It had been
shelved on **outcome-skill** grounds (residualised on QV+momentum the delta lost 71%), which
is a different axis from criterion (b)'s structural dispersion test. Its own write-up says
that if it is ever enabled the argument must be *"the identity is right"* on economics — which
is what criterion (b) asks.

## Result — it fails, and it fails in the same direction as the others

| config | n | total | between | within | between % | Δbetween | Δwithin |
|---|---:|---:|---:|---:|---:|---:|---:|
| A base (#1+#2) | 94 | 128.02 | **17.48** | 110.54 | 13.7% | — | — |
| E = A + C | 95 | 154.32 | **25.31** | 129.02 | 16.4% | **+7.82** | +18.48 |
| F = A + C + #2b + #3 | 95 | 154.81 | **27.02** | 127.79 | 17.5% | **+9.54** | +17.25 |

*(variances ×10⁻⁴)*

Between-sector variance **rises 45%** (17.48 → 25.31) and its share of total goes 13.7% →
16.4%. Criterion (b) requires it to fall. **FAILS.**

Coverage is *not* the explanation — n rises 94 → 95, so the repaired fix C no longer costs
invertibility, and it is not improving any statistic by dropping names.

## The mechanism, and why it inverts my expectation

I predicted fix C would compress the top of the spread: charging for growth should make
high-growth names look expensive. **The opposite happens.** Sector means, implied 5y CAGR:

| sector | A | E (+C) | Δ |
|---|---:|---:|---:|
| Technology | 20.8 | **24.0** | +3.2 |
| Basic Materials | 16.5 | 18.5 | +2.0 |
| Healthcare | 14.8 | 17.2 | +2.4 |
| Communication Services | 11.1 | 13.4 | +2.3 |
| Industrials | 13.2 | 15.0 | +1.8 |
| Energy | 11.9 | 13.3 | +1.4 |
| Consumer Cyclical | 10.1 | 11.2 | +1.1 |
| Utilities | 7.0 | 7.8 | +0.8 |
| Consumer Defensive | 10.1 | 10.0 | −0.1 |

The bar rises almost everywhere, and **rises most where it was already highest**. The reason
is straightforward once stated: if growth consumes capital, a given `g0` produces *less* free
cash flow, so repricing the same spot requires a *higher* `g0`. The identity is right and it
pushes the implied bar **up**.

## What that reframes

The recorded diagnosis has been that the kernel's implied bar is inflated because *"growth is
nearly free in the objective"*. These two statements cannot both be load-bearing:

- growth being free would make the implied bar too **low**, not too high;
- making growth costly (fix C) raises the bar further, worsening the very inflation the repair
  targets.

**So the bar's inflation is not caused by the missing reinvestment charge.** Fix C is
economically correct and aggravates the symptom. Those are compatible, and it means the
reinvestment identity should be argued on its own merits — never as part of this repair.

## Three leads closed; the direction of the required channel is now identified

| channel | Δbetween | why it fails |
|---|---:|---|
| #2b quality exit premium | +0.60 | gated to defensive sectors; acts on the bottom of the spread |
| #3 quality WACC compression | +0.43 | β-gated; same population |
| **C growth reinvestment** | **+7.82** | not gated, but raises the bar most where it is highest |

**No existing channel reduces between-sector variance. All three raise it.**

To *reduce* it, a channel must let high-multiple growth names justify their price with **less**
implied revenue growth — i.e. supply value from a source other than `g0`, weighted toward the
top of the spread.

The one structural gap left that satisfies both conditions is the **terminal margin, which is
regularised to the current margin**. A company credibly expected to expand margins — the
normal case in software and much of healthcare — has no channel to express that, so the
premium is forced into `g0`. That is growth-weighted by construction and it acts on the top of
the dispersion, which is exactly where #2b, #3 and C all fail to reach.

That is the candidate for the new channel. It is a design proposal, not a result, and it
should be built against the pre-registered criteria in
`prereg-b41-kernel-repair-criteria-2026-08-20.md` with both keys sabotage-tested first.
