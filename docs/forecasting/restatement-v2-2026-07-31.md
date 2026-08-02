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
| alpha t-stat | 8.02 | **3.97** | significant *before* short-side frictions |
| FF5+MOM R² | 0.258 | **0.355** | more factor-explained |

> **These headline rows exclude short-side frictions.** Adding the hard-to-borrow exclusion and
> assumed borrow fees takes Sharpe to **0.359** and alpha to **0.95% (t = 0.99)** at the base tier —
> see *The short leg* below. Do not quote the 0.910 / 4.46% without that ladder attached.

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

## The short leg: where the alpha actually goes

Adding the short-side frictions changes the conclusion, so the full ladder is reported rather than
any single line of it. Each row adds one thing to the row above.

| | Sharpe | ann ret | maxDD | FF5+MOM alpha | t |
|---|---|---|---|---|---|
| v1 PRE-FIX (published) | 1.698 | 8.5% | −7.2% | 7.71% | 8.02 |
| + F2/F3/universe (v2 headline) | 0.910 | 5.6% | −20.7% | 4.46% | 3.97 |
| **+ hard-to-borrow excluded, zero fee** | **0.616** | 3.4% | −16.4% | **2.40%** | **2.48** |
| + assumed borrow 0.5× | 0.488 | 2.7% | −17.6% | 1.68% | 1.74 |
| **+ assumed borrow 1.0× (base)** | **0.359** | 2.0% | −20.4% | **0.95%** | **0.99** |
| + assumed borrow 2.0× | 0.101 | 0.6% | −27.9% | −0.48% | −0.51 |

**FINAL, all corrections applied** (adds F9 per-instrument costs on Σ|Δw| with sqrt-impact at $50M
AUM, F12 anchor-price value denominators, and the tightened entry window):

| | Sharpe | ann ret | maxDD | alpha | t |
|---|---|---|---|---|---|
| published | 1.698 | 8.53% | −7.2% | 7.71% | 8.02 |
| + F2/F3/universe | 0.910 | 5.63% | −20.7% | 4.46% | 3.97 |
| + observed shortability + borrow | 0.283 | 1.55% | −17.7% | 0.61% | 0.62 |
| **+ F9 + F12 + entry window** | **0.159** | **0.76%** | −18.2% | **0.08%** | **0.09** |

**Alpha 0.08% at t = 0.09 is an exact null.** Every correction moved the number the same way and
none reversed — which is the pattern a real defect leaves. A mis-specified fix would have pushed
back somewhere along the ladder.

**The single largest step is the hard-to-borrow exclusion at ZERO fee: 0.910 → 0.616.** That is not
a cost assumption — it is simply removing short-leg names that could not realistically be borrowed
(< $300M market cap or < $5 price). A third of the remaining Sharpe was living in names the book
could not actually short.

Then fees finish the job. At the base tier the alpha is **0.95% with t = 0.99 — statistically
indistinguishable from zero.** At half the base tier it is marginal (t = 1.74). Only at zero
assumed fee does it clear t = 2.

**This reverses the "QV's alpha is real" reading** taken from the row above it, which was measured
before short-side frictions. But note carefully what it does and does not say:

* It is **NOT** "QV is repackaged HML+RMW." The loadings stay modest (HML 0.183, RMW 0.375) and R²
  stays ~0.355 throughout. QV is not a factor clone.
* It **IS** "QV's edge is concentrated in the short leg, in names that are expensive or impossible
  to borrow." Which is precisely what `ftd_pod` warned about in prose and never had applied to it:
  *"if the whole edge is the untradable short leg, it is a MIRAGE."*

So the adversarial review's headline prediction — that the equity leg would not survive scrutiny —
was right, and its stated *mechanism* (factor replication) was wrong. The real mechanism is
shortability.

**The honest summary: under any borrow assumption at or above half our base tiers, QV's alpha is
not statistically distinguishable from zero.**

### Breakeven: how high can borrow go before the edge dies?

Rather than estimating a fee that cannot be measured, solve for the fee at which the answer changes.
Borrow is a near-deterministic drag, so the net series is exactly linear in the assumed rate and the
solve is exact rather than interpolated.

| blended borrow (bps/yr, short notional) | alpha% | t |
|---|---|---|
| 0 | 2.40 | 2.48 |
| 36 | 2.04 | 2.11 |
| 71 | 1.68 | 1.74 |
| 142 *(our base assumption)* | 0.95 | 0.99 |
| 285 | −0.48 | −0.51 |

> **Alpha stays significant (t > 2) only below ~46 bps/yr. It reaches zero at ~236 bps/yr.**

**46 bps is not a plausible blended rate for this book.** General collateral — the *cheapest* tier,
large liquid names — is ~30 bps/yr. The QV short leg is the bottom tercile on quality *and* value.
Keeping the alpha significant would require borrowing a book of junk at barely above large-cap
rates. And this is already the blended rate across the short book *after* hard-to-borrow names have
been excluded, i.e. across the more borrowable remainder.

**So the L/S form is very likely dead regardless of the true fee, and a borrow-data purchase would
confirm that rather than rescue it.** That is a useful thing to know for $0: it removes ORTEX from
the critical path for this decision. The reason to archive borrow data now is to support *future*
short-side work, not to re-litigate this one.

It also sharpens why the long-only active form matters: it requires no borrow at all, so this entire
question is moot for it.

### The shortability proxy was badly calibrated — and the observed signal is worse for the book

The $300M / $5 thresholds were a guess. `sec_fails_to_deliver` (23.2M rows, 2009-07 →) lets them be
graded against OBSERVED borrow failure on the 2009+ overlap:

| anchor | names | proxy flags | FTD flags | both | **FTD-only** | proxy-only | recall | precision |
|---|---|---|---|---|---|---|---|---|
| 2012-01 | 2,860 | 486 | 614 | 121 | **493** | 365 | 19.7% | 24.9% |
| 2015-01 | 3,331 | 425 | 673 | 114 | **559** | 311 | 16.9% | 26.8% |
| 2018-01 | 3,349 | 457 | 669 | 140 | **529** | 317 | 20.9% | 30.6% |
| 2021-01 | 3,843 | 832 | 962 | 295 | **667** | 537 | 30.7% | 35.5% |
| 2024-01 | 3,350 | 574 | 699 | 220 | **479** | 354 | 31.5% | 38.3% |

**The proxy was wrong in both directions.** It caught only 17–32% of names with persistent borrow
failures, and only 25–38% of what it flagged actually failed. At every anchor the **FTD-only** column
— observed-hard names the proxy cleared as borrowable — is *larger than the overlap*. The proxy
missed more than it caught.

That means the F4 exclusion was **under-excluding**, so its 0.616 was too generous. Replacing the
proxy with a hybrid (observed fails ∪ proxy, degrading to proxy-only before 2009) confirms it:

| shortability rule | Sharpe | ann ret | maxDD | alpha | t |
|---|---|---|---|---|---|
| proxy $300M/$5 + borrow 1.0× | 0.359 | 1.98% | −20.4% | 0.95% | 0.99 |
| **hybrid observed-FTD + borrow 1.0×** | **0.283** | 1.55% | −17.7% | **0.61%** | **0.62** |

**Better data made the book worse.** That is the direction that matters: the L/S result did not
survive replacing a guess with a measurement, which is a stronger conclusion than the breakeven
alone. (maxDD improves because excluding more junk shorts genuinely removes tail risk — the one
thing the exclusion gives back.)

Recall and precision both drift upward over time (19.7% → 31.5%). Most likely the nominal $300M/$5
cutoffs age badly against market-level drift; worth adjusting if the proxy is ever needed as more
than a pre-2009 fallback.

### The caveat that cuts both ways

The borrow levels are **assumptions**, not measurements, because no PIT borrow history exists in
data in hand. The result is therefore assumption-sensitive across exactly the range where the answer
changes: t = 2.48 at zero fee, 0.99 at base. **That sensitivity is itself the finding** — it means
the viability of the entire equity leg currently rests on a number we cannot measure.

Two consequences follow directly:

1. **A dated borrow feed (ORTEX, ~$350–950/yr) is now the highest-value data purchase on the board.**
   It is no longer a "corr-check, low priority" item as the data-requirements matrix has it — it is
   the input that decides whether the book's main leg works.
2. **The long-only / long-tilted variant becomes the important question.** If the edge is
   short-concentrated and the short leg is untradeable, a long-tilted QV book may be the actual
   deployable product. That is cheap to measure with machinery already in place.

---

## Is there a deployable equity book at all? — yes, but not the one being built

The F4 result forces the question. Three forms of the same QV signal, same 259 months, same panel:

| form | Sharpe | ann ret | maxDD | alpha | t | mkt β | R² |
|---|---|---|---|---|---|---|---|
| **long-only** (absolute) | 0.457 | 9.7% | −57.4% | **−0.02%** | **−0.01** | **1.011** | **0.835** |
| **long vs sector-matched universe** (active) | **0.729** | 2.0% | −9.2% | **+1.51%** | **2.90** | 0.013 | 0.313 |
| L/S, borrowable names only, borrow charged | 0.359 | 2.0% | −20.4% | 0.95% | 0.99 | 0.038 | 0.415 |

*(The L/S row reproduces `rebuild_series` exactly — an independent one-pass implementation landing on
the same four figures, which is the check that this table is measuring what it claims.)*

**Long-only, in absolute terms, is pure beta.** Market β = 1.011, R² = 0.835, alpha = −0.02% at
t = −0.01. That is as clean a null as this stack has produced. Here the adversarial review's
"repackaged factor premia" claim is exactly right — a long-only quality+value book *is* HML + RMW +
market, and you would buy it as an ETF.

**The active form is where the skill is.** Long top-tercile measured against its sector-matched
universe earns **+1.51%/yr FF5+MOM alpha at t = 2.90**, with market β 0.013 and small factor
loadings — and it **requires no shorting at all**, so none of the borrow assumptions that dominate
the L/S result apply to it.

So the deployable object is **a long-only ACTIVE equity book benchmarked to a sector-matched
universe**, not a market-neutral L/S fund. That is a different product with different economics:

* It is an **overlay on an equity allocation**, not an absolute-return strategy. The −9.2% figure is
  the *active* drawdown; a holder still wears the full −57% market drawdown underneath.
* The edge is **modest and honest**: ~2%/yr active return. That is a real active-management result,
  not a hedge-fund one.
* It **sidesteps the binding constraint entirely.** The whole F4 problem — a third of the Sharpe
  living in unborrowable names, plus fees on an assumption we cannot measure — vanishes when nothing
  is shorted.

### Does the 1.51% survive the search that produced it? — yes (F6 + F8)

`qv` was chosen from the nine candidates in `factor_blend.BLENDS` after seeing the whole history, so
the number had not paid for its own selection. Three tests, all on the active return:

**1. The search landscape — what `qv` was selected FROM.**

| spec | Sharpe | ann ret | alpha% | t |
|---|---|---|---|---|
| blend3 | 0.503 | 2.30% | 2.04 | 3.28 |
| **qv** *(selected)* | **0.729** | 2.03% | **1.51** | **2.90** |
| qvm | 0.620 | 2.29% | 1.87 | 3.29 |
| qvlv | 0.449 | 2.32% | 2.58 | 3.37 |
| cons | 0.490 | 2.32% | 2.48 | 3.51 |
| value | 0.478 | 2.10% | 1.54 | 2.66 |
| quality | 0.418 | 1.33% | 0.90 | 1.66 |
| momentum | 0.308 | 1.89% | 1.75 | 2.45 |
| lowvol | 0.262 | 2.03% | 2.89 | 2.83 |

**Every one of the nine has positive active alpha**, t from 1.66 to 3.51. This is the important
line. A cherry-picked result looks like eight specs scattered around zero and one lucky winner;
this looks like a family that works. Note also that `qv` has the best *Sharpe* but one of the
*lower* alphas — so the selection was not made on the metric now being defended, which is the
opposite of the pattern that would indicate mining.

**2. Walk-forward selection.** Choosing the spec each month by best trailing Sharpe on prior months
only, then taking the next month's return:

| | Sharpe | ann ret | alpha | t |
|---|---|---|---|---|
| fixed `qv` (the in-sample choice) | 0.723 | 2.11% | 1.52% | 2.56 |
| **walk-forward selected** | **0.666** | 2.05% | **1.51%** | **2.27** |

The procedure costs **~0.06 of Sharpe**, not the edge. And walk-forward picked `qv` in **208 of 223**
months — the choice was stable, not a hindsight artifact.

**3. Deflated Sharpe (F6), n_trials = 9.** Observed 0.728 against a best-of-nine null benchmark of
0.218; **deflated Sharpe probability 0.9915, passes at 95%** (skew 0.33, kurtosis 5.71 — the fat
tails that F2's winsorization used to hide, now correctly penalised).

**Two honest limits on this.** The nine specs are blends of the same four underlying factors, so the
*effective* number of independent trials is well below nine — the benchmark uses the realised
dispersion of trial Sharpes, which handles that correctly but leniently. And nine counts only the
blend search: the universe rule, tercile shape, sector-neutrality, monthly cadence and horizon were
all chosen too. **`n_trials = 9` is a lower bound on the true search.**

### Re-run after F9 + F12 (the final numbers for the sealed book)

| | Sharpe | ann ret | maxDD | alpha | t | deflated Sharpe |
|---|---|---|---|---|---|---|
| before F9/F12 | 0.729 | 2.03% | −9.2% | 1.51% | 2.90 | 0.9915 |
| **after F9/F12** | **0.703** | 2.02% | **−7.6%** | **1.55%** | **2.87** | **0.9734** ✓ |

The claim holds — but by less. Costs took ~0.03 of Sharpe (a long-only book has no borrow and about
half the L/S turnover), drawdown *improved*, and the deflated Sharpe still clears 0.95. Skew turned
negative (+0.33 → −0.37) and kurtosis rose (5.71 → 6.63): honest costs leave a fatter left tail,
which the deflation now correctly penalises.

**A finding that must NOT be acted on yet.** F12 fixed the value factor's denominator specifically,
and it improved value enough that **`value` alone now dominates the selected `qv` blend** — Sharpe
0.769 vs 0.703, alpha 2.28% (t 3.86) vs 1.55% (t 2.87). The selected specification is no longer the
best on either metric.

Switching to `value` *because it now looks best* is precisely the selection error this whole
registration exists to prevent, and it would not be a free switch: it would be a tenth trial, chosen
on the outcome. The pre-registered route is a **new registration id with `family_size`
incremented**, not a swap. Two things argue against urgency anyway: walk-forward selection still
picks `qv` in **201 of 223** months, and walk-forward now marginally *beats* the fixed choice
(Sharpe 0.685 vs 0.678, alpha 1.74% vs 1.59%) — so the procedure, not the hindsight pick, is what is
carrying the result.

---

## The pod family, once the search is priced (F6)

22 candidate pods were searched and ~10 admitted on `pod_admission(corr < 0.30, sharpe > 0.20)` —
two unargued constants, evaluated on full-sample series, with no family-wise correction. Applying a
deflated Sharpe with `n_trials = 22`:

| pod | n | Sharpe | corr to book *(leave-one-out)* | DSR prob | orig gate | + deflation |
|---|---|---|---|---|---|---|
| merger_arb | 309 | 0.418 | −0.165 | 0.870 | ✓ | ✗ |
| fx_carry | 533 | 0.400 | −0.213 | 0.817 | ✓ | ✗ |
| country_rotation | 345 | 0.318 | −0.079 | 0.622 | ✓ | ✗ |
| cot_positioning | 245 | 0.295 | −0.063 | 0.559 | ✓ | ✗ |
| futures_trend | 245 | 0.287 | 0.017 | 0.547 | ✓ | ✗ |
| qv_factor *(L/S)* | 259 | 0.283 | 0.074 | 0.545 | ✓ | ✗ |
| credit_carry | 287 | 0.274 | 0.061 | 0.527 | ✓ | ✗ |
| carry_curve | 288 | 0.246 | −0.016 | 0.471 | ✓ | ✗ |
| macro_rotation | 312 | 0.102 | 0.000 | 0.212 | ✗ | ✗ |
| long_vol_tail_mt | 186 | −0.032 | −0.176 | 0.132 | ✗ | ✗ |

**No pod's standalone Sharpe clears a multiplicity-corrected bar at 95%.** The best, merger_arb, sits
at 0.870 — suggestive, below the conventional threshold.

**Three qualifications, because this test is easy to over-read:**

1. **It is the wrong test for the hedges.** `long_vol_tail_mt` (Sharpe −0.03) and arguably
   `macro_rotation` were admitted on `pod_admission`'s explicit `crisis_hedge` branch, not on
   standalone alpha. You do not buy insurance for its Sharpe. Deflating a hedge's standalone Sharpe
   is a category error; they should be judged on stress-window P&L (F10), which is still outstanding.
2. **0.87 is not "no evidence."** It is "not 95% confident." Reported as a probability rather than a
   binary so the distinction stays visible.
3. **`n_trials = 22` may over-tax the canonical pods.** Carry, trend and merger-arb are motivated by
   long-standing published literature, not by mining our own data, and a strong prior arguably should
   not pay the same tax as a discovered signal. Against that: the memos themselves document a repair
   loop (credit HYG→LQD, COT v1→v2, carry v1→v2→per-market, options-flow admitted then de-admitted),
   and that *is* mining. 22 remains a lower bound on the true count.

**The correlations, notably, are excellent.** Leave-one-out corr-to-book spans −0.213 to +0.074 —
these pods genuinely are decorrelated, and that part of the design works. The deflation tests
standalone alpha, not diversification value.

But that is precisely the problem. The √N argument requires s̄ > 0 to be *established*, not assumed.
Diversifying across ten books whose individual edges cannot be distinguished from the best draw of a
22-way search does not manufacture an edge — it averages ten things that may each be noise. The
elite-Sharpe memo called s̄ "the binding constraint"; the stronger and more accurate statement is
that **s̄ is not yet established at all once the search is priced.**

*Method note: corr-to-book is leave-one-out. Correlating a pod against a book containing itself is
self-correlation — merger_arb runs 30.9% vol, so in an equal-capital book it dominates the book's own
variance and scored 0.765 against itself before this was fixed.*

---

## Tail risk (F10): the gate was wrong in BOTH directions

Unconditional ρ averages the quiet 90% of months, where these pods genuinely are independent, with
the 10% that decide whether a levered book survives. Two measurements the desks run and this stack
did not:

### Tail-conditional correlation (leave-one-out book)

| pod | uncond ρ | ρ in book's worst decile | Δ | pod return in book's tail |
|---|---|---|---|---|
| **fx_carry** | **−0.213** | **+0.246** | **+0.459** | +1.44% |
| credit_carry | 0.061 | 0.191 | +0.130 | +0.22% |
| futures_trend | 0.017 | 0.101 | +0.084 | −0.11% |
| **long_vol_tail_mt** | −0.176 | **−0.271** | −0.095 | **+4.83%** |
| merger_arb | −0.165 | −0.189 | −0.024 | +1.07% |
| qv_factor | 0.074 | −0.071 | −0.145 | +0.33% |

**`fx_carry` is flagged fair-weather.** It looks like the book's best diversifier unconditionally
(−0.213) and its correlation **flips positive (+0.246) exactly when the book is losing**. Its own
annotation said "risk-ON / crisis-fragile → NOT a hedge"; this is that sentence as a number.

### Stress panel — cumulative return per named window

| pod | dotcom | **GFC** | EU 2011 | china 15 | volmg 18 | **COVID** | infl 22 |
|---|---|---|---|---|---|---|---|
| merger_arb | +82.7% | **−43.2%** | +10.0% | +6.0% | −1.3% | **−22.4%** | −5.0% |
| fx_carry | +13.9% | **−17.1%** | −1.4% | −0.3% | −1.1% | −5.3% | +1.3% |
| credit_carry | −1.7% | **−18.1%** | +0.5% | −1.4% | +1.2% | +10.7% | +5.6% |
| long_vol_tail_mt | — | — | +24.2% | −15.3% | +23.9% | **+84.0%** | −6.1% |
| carry_curve | +3.5% | +14.9% | +27.2% | +3.8% | −1.2% | +2.3% | −0.8% |
| qv_factor | — | +14.3% | −1.8% | +3.7% | +0.4% | −1.4% | +0.1% |

**A pod can pass the tail-ρ test and still be destroyed by a crisis.** `merger_arb` has *excellent*
tail correlation to the book (−0.189) and lost **43% in the GFC and 22% in COVID**. The book's worst
decile is driven by whichever pod is largest; the named crises are when the world breaks. They are
different events, and both tests are needed — which is why the panel is fixed in code rather than
chosen per pod.

### The hedges pay — and the Sharpe test was defaming them

| pod | pays in crisis? | positive windows | mean crisis return |
|---|---|---|---|
| **long_vol_tail_mt** | **yes** | 3 / 5 | **+22.1%** |
| macro_rotation | yes | 5 / 7 | +4.4% |
| country_rotation | yes | 5 / 8 | +1.7% |

`long_vol_tail_mt` has a standalone Sharpe of **−0.03** and a deflated-Sharpe probability of **0.132**
— dead last on the F6 table — and it made **+84% in COVID**, +24% in Volmageddon, +24% in the 2011 EU
crisis, and averages **+22.1%** across the crises it lived through. That is exactly what insurance
looks like: it bleeds in calm markets and pays when it matters. **Judging it on Sharpe was a category
error**, and F6's verdict on it should be disregarded rather than stacked with F10's.

### What this means for the gate

The admission rule was wrong in both directions at once:

* it **penalised hedges that work** — they were only ever going to fail a standalone-Sharpe bar; and
* it **passed alpha pods that break in crises** — `merger_arb`, `fx_carry` and `credit_carry` all
  clear `corr < 0.30` comfortably and all lose heavily in the GFC.

The fix is to route admission by the pod's *claimed role*: alpha pods face deflated Sharpe plus the
stress panel, hedges face the stress panel alone. `pod_admission` already has a `crisis_hedge` branch
— it just never verified the hedging, and it never looked at the tail.

---

## What is still not in these numbers

Stated so the v2 figures are not over-read in turn:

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

---

## Addendum 2026-08-02 — a fourth correction, to the same memo's §2

`path-to-elite-sharpe-v1.md` §2 named the transfer coefficient "the largest free multiplier in the
stack" and "the single highest-return work available," worth **1.4–1.8× on IR**. It was built and
measured. **The claim is false on this book, and both of its cited endpoints were also wrong.**

| | §2 assumed | measured |
|---|---|---|
| TC, tercile sort | 0.45–0.60 | **0.361** L/S · **0.324** long-only |
| TC, MVO vs a risk model | 0.80–0.90 | **0.664** |
| IR multiplier delivered | 1.4–1.8× | **none** |

Four measurements over 256–259 months agree. On the long-only ACTIVE book — the only one with
surviving alpha — raising TC 2.49× moved Sharpe **0.620 → 0.472**, with max drawdown going −8.3% →
−25.3%. A pre-registered follow-up that calibrated score → E[r] walk-forward also **KILLED**: no arm
cleared its bar.

**The mechanism, which is the part worth carrying forward.** §2's diagnosis of the tercile sort was
mechanically right — it does discard magnitude, TC really is ~0.36. The *inference* was wrong,
because **the score is not proportional to expected return.** Measured by within-sector decile:

| D0 | D1 | D2–D4 | D5 | D6 | D7 | D8 | D9 |
|---|---|---|---|---|---|---|---|
| **−1.02%** | −0.16% | ~0.00% | +0.20% | +0.26% | **+0.29%** | +0.23% | **+0.14%** |

Non-monotone at the top, 88% of the spread in D0 alone, D2–D4 statistical zeros. Weighting
proportionally to score funds the noise and overweights the weakest part of the long side, so
maximising TC **misallocates by construction**. And because the positive side is nearly flat, almost
all exploitable content is "avoid D0" — which a long-only tercile book already does by never buying
the bottom third.

**This is the same conclusion the borrow work reached from the other direction.** The QV signal's real
content is a **short-side** effect; the short side is unborrowable; the L/S book dies at t = 0.09 once
borrow is priced. Construction cannot recover what is not there.

**Nothing published changes.** `qv_active:v1` stands; MVO is not adopted and has no production
importer; the risk model is retained for reporting only. Detail:
`result-construction-lever-v1.md`, `result-score-calibration-v1.md`.
