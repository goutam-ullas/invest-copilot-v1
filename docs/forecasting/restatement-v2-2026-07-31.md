# Restatement v2 — what the measurement fixes did to the published figures

*2026-07-31 · supersedes all pre-2026-07-31 equity-book figures · companion to
`adversarial-review-quant-stack-v1.md`*

Every equity-book number published before 2026-07-31 was produced by code carrying four defects.
This document states what they were, which direction each biased the result, and what the figures
become once they are removed. **The v1 numbers should not be quoted again.**

Nothing here is a new strategy or a re-optimisation. The signal, the weights, the universe rule and
the cost model are unchanged except where a defect *was* one of those things.

---

## The headline

| QV equity leg (`qv_factor:v1`) | v1 (published) | **v2 (restated)** | change |
|---|---|---|---|
| Sharpe (ann) | 1.698 | **0.910** | **−46%** |
| Annual return | 8.5% | **5.6%** | −34% |
| Annual vol | 5.0% | **6.2%** | +24% |
| **Max drawdown** | **−7.2%** | **−20.7%** | **2.9× deeper** |
| FF5+MOM alpha (ann) | 7.71% | **4.46%** | −42% |
| alpha t-stat | 8.02 | **3.97** | still significant |
| FF5+MOM R² | 0.258 | **0.355** | more factor-explained |

`qv_factor:v2` (the +NSI track) moves the same way: Sharpe 1.734 → 0.986, alpha 8.74% → 5.38%.

Both are 259 months, 2005-01..2026-07 — identical span, so this is a like-for-like restatement, not
a different sample.

**The drawdown is the number that most misled.** A book presented as having a −7.2% worst case
actually had −20.7%. Anyone sizing a position off the published figure was working with a risk
estimate roughly a third of the truth.

---

## What changed, and which way each defect cut

**1. Realized-return winsorization removed (F2).** Forward returns were clipped at p2/p98 *within
each anchor* before the L/S spread was formed. You cannot know the percentiles of the forward-return
distribution at trade time, so no book could have earned the clipped return. Its dominant effect was
to suppress variance — which is why vol rose 24% and maxDD nearly tripled when it was removed.

Found in **11 places**, not the 3 the review reported. The most consequential was
`book_backtest._winsor_realized`, whose own docstring called it *"MANDATORY spine discipline —
survivorship-free / mid-cap fat tails otherwise flip L/S signs"*, and which the **pod admission
gate** reached through a second path. Pods were therefore compared to each other on clipped
outcomes, systematically under-crediting any pod whose edge lives in the tail. That is a
directional distortion of *which pods hold seats*, not only of the reported level.

**2. Exit-side survivorship fixed (F3).** The panel was survivorship-free in membership and
survivorship-biased in realization: the forward price was the last bar within 15 days of the horizon
end, so a name that stopped trading mid-hold returned `None` and was dropped by every downstream
filter. Names were scored, assigned to a leg, and then deleted from the cross-section *because of
what happened to them*. Delistings now carry a terminal mark, classified against the existing
merger-arb deal database so the bankruptcy haircut applies only to non-deal exits.

**3. Tradeable-universe entry filter added.** Once F3 stopped discarding delisted names, the fat
tail turned out to be a *mixture*:

```
LRCI  $0.0001 -> $0.05     +49,900%   sub-penny shell — untradeable
CLWA  $0.0020 -> $0.02        +900%   sub-penny shell — untradeable
GEVA  $94.14  -> $238.60      +153%   REAL — a genuine mid-2015 takeout
ICEL  $6.40   -> $16.55       +159%   REAL
```

So `_winsor_realized` was pointing at a real problem and reaching for a non-implementable fix.
Clipping the outcome discards the sub-penny arithmetic *and* the genuine acquisitions, and is a
look-ahead besides. Excluding untradeable names **at entry** (≥ $1, ≥ $1M/day ADV — both knowable at
trade time) keeps the real ones and states the capacity assumption explicitly instead of burying it
in a percentile. The liquidity floor matches the $1M standard already in `pit_survivorship_test`.

Cost: **37–43% of the panel** (5,282 → 3,331 names at the 2015 anchor). This is the largest single
change and it is a deliberate redefinition of what book is being claimed.

**4. Block bootstrap (F5).** `_anchor_block_ci` resampled anchors *independently* while calling
itself a block bootstrap, reproducing the naive iid SE exactly. With monthly anchors and 365d holds,
adjacent observations share ~11/12 of their window. Replaced with a circular block bootstrap:
**block=1 degenerates to iid (1.00×) and block=12 gives 2.79×**, so **the MDE roughly triples**.

This does not move the QV figures above (that series is monthly non-overlapping). It moves every
`clears_mde` **admission decision**, all of which were made against an anti-conservative bar and
need re-running.

---

## What survived

**QV's alpha is real.** The adversarial review predicted FF5+MOM alpha ≈ 0 — that the equity leg was
purchasable HML+RMW in an ETF wrapper. **That prediction was wrong.** After every fix above, QV
still shows **+4.46%/yr FF5+MOM alpha at t = 3.97**, with modest loadings (HML 0.183, RMW 0.375) and
R² of 0.355 — a factor clone would show large loadings and high R².

The loadings and R² both *rose* under remediation, which is the expected direction: the defects were
contributing non-factor "return" that inflated the intercept.

So the honest description is not "factor replication." It is **a genuine but much smaller alpha than
was published** — roughly half the Sharpe, a third less return, and three times the drawdown.

---

## What is still not in these numbers

Stated so the v2 figures are not over-read in turn:

- **No borrow cost (F4).** The QV short leg is by construction the low-quality, expensive tercile —
  exactly where borrow runs 100–1000+ bps and availability is intermittent. This is the outstanding
  fix most likely to bite the 0.910. Estimated impact 0.15–0.30 of Sharpe.
- **Costs are still one global 10bps constant, entry-side only** in the equity leg (F9).
- **Pod admissions have not been re-run** against the corrected MDE (F5) or with multiplicity
  control (F6).
- **Specification selection is not walk-forwarded** (F8): QV's 0.5/0.5 quality+value blend and the
  sector-neutral tercile shape were chosen on this same history.
- **`merger_arb` carries equity beta** (mkt 0.438, HML 0.585) — materially less orthogonal than its
  unconditional correlation implied, which is direct evidence for the F10 tail-dependence argument.

---

## Provenance

- Pre-fix figures frozen in `docs/forecasting/baseline_pre_fix.json` before any code changed.
- Post-fix series staged as `qv_factor:v1r2` / `qv_factor:v2r2` rather than overwriting the
  canonical rows — `rebuild_series` upserts per month, so a mid-run failure would have left the
  table silently half pre-fix and half post-fix. Promotion is a separate deliberate step.
- Reproduce the v1 numbers on the current code with `EVAL_WINSOR_REALIZED=1` (the A/B flag exists
  precisely so the old figures stay reproducible).
- Guards: `services/api/tests/test_measurement_guards.py`, 14 tests, each written to fail on the
  pre-fix code for the specific reason named.

## Corrections to the review itself

Two claims in `adversarial-review-quant-stack-v1.md` did not survive contact with the data, and are
corrected here rather than quietly dropped:

1. **"F2 affects three sites"** — it was eleven.
2. **"QV is probably repackaged HML+RMW"** — refuted. Alpha survives at t = 3.97.

A third correction, to `path-to-elite-sharpe-v1.md`: that memo assumed s̄ ≈ 0.35 and ρ ≈ 0.12. The
measured values are **s̄ = 0.40** and **ρ = 0.0095**. The much lower ρ raises the formula's ceiling,
but the formula does not describe this book — realized equal-capital Sharpe is 0.684 against a
predicted ~1.6, because pod vols span 5.0% to 30.9% and equal-*capital* is nowhere near equal-*risk*.
Allocation alone already moves 0.684 → 1.661.
