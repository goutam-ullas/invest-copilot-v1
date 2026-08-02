# Adversarial Review — the end-to-end quant research stack, benched against top-tier funds

*Review memo · 2026-07-31 · adversarial pass, code-anchored*

> **STATUS 2026-07-31 (post-remediation). Two of this memo's own claims were WRONG. Read
> `restatement-v2-2026-07-31.md` alongside it.**
>
> 1. **F1's prediction is REFUTED.** This memo argued the equity leg was probably purchasable
>    HML+RMW. It is not. After every fix below, `qv_factor` still shows **+4.46%/yr FF5+MOM alpha at
>    t = 3.97**, with modest loadings (HML 0.183, RMW 0.375) and R² 0.355. A factor clone shows large
>    loadings and high R². The alpha is smaller than published but real.
> 2. **F2 was ELEVEN sites, not three.** The count below is a ~4× undercount. The missed sites
>    include `book_backtest._winsor_realized`, which reaches the pod admission gate by a second path.
> 3. **F4 could not be built as specified.** `finra_short_interest` holds a single settlement date
>    (2026-06-15); no PIT borrow history exists in data in hand, so borrow is now an explicitly
>    labelled ASSUMPTION with a mandatory sensitivity sweep, not a measurement.
>
> What the remediation DID establish, on identical 259-month spans: QV Sharpe **1.698 → 0.910**,
> maxDD **−7.2% → −20.7%**. The drawdown, not the Sharpe, is the figure that most misled.

**Scope.** The forecasting/fund track as it stands on `main`: the survivorship-free Sharadar factor panel
(`deep_backbone`/`factor_library`), the deterministic equity leg (`qv_pod`), the 22 pod modules, the pod
admission gate (`pod_orthogonality`/`combined_book.pod_admission`), the five allocator tracks
(`combined_book.persist_multistrat_*`), the write-once forward ledger (`forward_ledger`), and the
pre-registration layer (`measurement_universe`/`arm_registry`/`process_gates`).

**Posture.** This is an adversarial review, so it is almost entirely about what is wrong. That is a deliberate
distortion — §0 exists so the distortion is legible. Every claim below cites the file and line that supports it;
where I estimate a magnitude I say so.

---

## §0 — What is genuinely strong (so the critique lands in proportion)

Five things here are better than what most real funds run internally, and they should not be traded away while
fixing the rest.

1. **Write-once seals with a forward-vs-backtest provenance guard.** `forward_ledger.anchor_provenance`
   distinguishes "sealed at the anchor" from "sealed 569 days later" and disqualifies the latter from the forward
   record. It was built *because* it caught your own `-6.04%` number. Almost no fund can produce this; the ones
   that can, can't prove it.
2. **A measured null floor.** `-0.067`, not zero (`arm_registry:23`, `forward_ledger:558`). Quoting a threshold
   against zero when the pipeline's own noise floor is negative is the most common silent error in this field.
3. **A frozen, hashed measurement universe with self-disclosed biases** (`measurement_universe`), where the git
   history *is* the pre-registration and the SHA makes a quiet edit detectable.
4. **Real pre-registration with a stated multiplicity penalty** on the LLM arms (`arm_registry.PRE_REGISTRATION`):
   one primary, Bonferroni family_size=3, validity conditions that invalidate the run rather than the result.
5. **A demonstrated willingness to kill your own findings.** Options-flow admitted and de-admitted the same day
   for a lookahead artifact (`combined_book:199`); the multibagger screen returned NEGATIVE; HF options NO-GO; the
   overnight pod died at a 1.49bps breakeven; the demean lesson was accepted rather than argued away. This is the
   rarest item on the list.

And the strategic call is right: you are an AQR-quadrant shop, the Medallion quadrant is infrastructure you cannot
buy, and the durable asset is a verifiable record rather than a headline Sharpe.

Everything below is what a Millennium risk committee, a Citadel GQS quant, or an AQR referee would do to it.

---

## §1 — Findings, ranked by how much they move the headline number

### F1 — CRITICAL. The flagship equity leg has never been tested for alpha.

`ff_alpha.py` exists for exactly one purpose, stated in its own docstring: *"the instrument that separates ALPHA
from repackaged factor premia … IC IS NOT ALPHA."* It is pointed at exactly one strategy —
`ff_alpha.run()` → `momentum_monthly_returns` (`ff_alpha.py:168-178`), within-sector 12-1 momentum, which is
Carhart MOM tested against itself as a sanity check. Its only external importer is `regime_descriptive.py:67`,
which calls the same momentum series.

**It has never been run on `qv_factor:v1`, on any admitted pod, or on any of the five multistrat tracks.**
(`grep -rn "regress_on_ff\|net_return_series" app/evals/` — no intersection.)

The QV leg is `0.5·z(quality) + 0.5·z(value)`, sector-neutral tercile L/S (`qv_pod:40`, `qv_capacity._score_qv`).
That is a definitional RMW + HML portfolio. It is also floored at **60% of the book's capital**
(`combined_book.EQUITY_FLOOR = 0.60`). So the majority of the book's risk sits in a leg whose alpha, on the
evidence present in this repo, is untested — and whose most likely honest answer is "≈ 0 against FF5+MOM,"
because AQR publishes value at ~0.53 and defensive/quality at ~0.68 standalone and a sector-neutral 50/50 of two
near-orthogonal premia lands mechanically in the 0.8–0.9 band before any of the frictions in F2–F4 are removed.

This is the single most important unanswered question in the stack and it is **one afternoon of work**:
`regress_on_ff(qv_pod.net_return_series(), load_ff_factors())`. Until it is answered, "standalone ~1.70 in-sample
/ ~1.64 walk-forward OOS" is not a claim about skill.

If α is not significantly positive, the honest description of the book becomes *"a carefully engineered low-cost
factor replication with a diversifier overlay."* That is a legitimate and sellable thing. It is a completely
different claim from the one the memos currently imply.

### F2 — CRITICAL. Forward realized returns are winsorized. That is not implementable, and it inflates every Sharpe in the equity stack.

Three independent code paths clip the **realized forward return** cross-section at p2/p98 *before* forming the L/S
spread:

- `qv_pod.rebuild_series:185-188` (and `rebuild_series_v2:343-346`) — the sealed QV net series
- `qv_capacity._ls:104` — the capacity/size-decay study
- `pod_orthogonality._realized_at_horizon:57-59` — the pod admission gate itself

You cannot know the 2nd and 98th percentile of forward returns at trade time. Winsorizing *scores* is fine and
implementable — `book_construction` does this deliberately for capacity reasons, and that is correct. Winsorizing
*outcomes* is a look-ahead that removes exactly the fat tails: the short that goes to −90%, the long that doubles
on a takeout. Its dominant effect on a monthly cross-section is to **cut the numerator's variance**, which raises
Sharpe mechanically.

It also contaminates the admission gate (F6): pods are compared on winsorized outcomes, so pods whose edge lives
in the tail are systematically under-credited and pods whose edge is a smooth middle-of-distribution tilt are
over-credited. That is a *directional* distortion of which pods got seats.

**Fix:** delete outcome winsorization everywhere; keep score winsorization. If tail returns genuinely destabilize
the estimate, dampen with a PIT-estimable rule (trailing-vol-scaled position sizing, a hard name cap — both of
which you already have in `book_construction`), never with an ex-post percentile. Re-quote every affected number.
**The delta is itself the finding.**

### F3 — HIGH. "Survivorship-free by construction" is true at entry and false at exit.

`deep_backbone.py:6-14` claims the panel is survivorship-free because delisted names are included for the dates
they traded. That is true of *membership*. It is not true of *realization*:

```python
# deep_backbone.build:141
fwd = {h: _closeadj_asof(conn, (ad + timedelta(days=h)).isoformat(), window=15) for h in HORIZONS}
...
realized[h] = (f / c0 - 1.0) if (f and c0 > 0) else None   # :154
```

`_closeadj_asof` returns the latest bar within a 15-day window. A name that stops trading more than 15 days before
the horizon end has no bar, gets `realized[h] = None`, and is then dropped by every downstream `if rr is not None`
filter (`qv_pod:179`, `qv_capacity:98`).

So a name is scored, assigned to the long or short tercile, and then **deleted from the cross-section if and only
if it delisted during the holding period.** That is selection on outcome. Bankruptcies concentrate in the short
leg (low quality, expensive) and cash acquisitions concentrate in the long leg (cheap and good), so the two
biases push opposite ways — the net is unknown, unmeasured, and currently *asserted to be zero* by a docstring.

**Fix:** carry a terminal return from Sharadar `ACTIONS` — deal consideration for M&A, the delisting/liquidation
value or −100% for bankruptcies — and re-quote. `pit_survivorship_test.py` already implements exactly this
measurement discipline for the *universe*; it needs its exit-side twin. If the answer is "≈ 0," you gain the right
to keep the docstring.

Two smaller siblings in the same function:
- `_closeadj_asof(anchor, window=12)` (`deep_backbone:85`) permits an **entry price up to 12 days stale**. For an
  illiquid name whose last print precedes the anchor, the book captures return it could not have earned. Require a
  bar within ~3 days or drop the name.
- `_sectors` (`deep_backbone:78`) reads `sharadar_tickers.sector`, a **current-state** table, and applies today's
  classification to 2000-era anchors. The 2018 GICS Communication Services rewrite alone moves GOOGL/META/DIS
  across the sector boundary that the whole book neutralizes on. Small, but it is a genuine backward leak in the
  neutralization scheme, and Sharadar ships historical sector.

### F4 — HIGH. There is no borrow cost anywhere in the book.

`grep -rn "borrow\|short_fee\|stock_loan\|rebate" app/evals/*.py` returns only prose. `COST_BPS` is the entire
friction model across all 22 pods. There is no stock-loan fee, no hard-to-borrow screen, and no short-availability
constraint on any L/S book.

The QV short leg is, by construction, the bottom tercile on quality *and* value within each sector — the
low-quality, expensive, often-distressed population. That is precisely where borrow runs 100–1000+ bps annually
and where availability is intermittent or absent.

You already know this. `ftd_pod.py:19-21` says it in plain language: *"in the hard-to-borrow / meme tail (GME-class)
you often CAN'T actually short … if the whole edge is the untradable short leg, it is a MIRAGE."* The check was
built for one pod and never generalized to the leg that carries 60% of the book.

**Estimated impact:** a blended 150–300 bps/yr borrow on the short side of a ~10%-vol market-neutral book is
roughly **0.15–0.30 of Sharpe** — a material fraction of the distance between "factor replication" and "alpha."
The long-leg-vs-short-leg attribution that `ftd_pod` already implements should be run on QV; if the edge is
short-concentrated in unborrowable names, the number is not real.

### F5 — HIGH. The "anchor-block bootstrap" is not a block bootstrap, and does not correct the overlap it names.

```python
# book_backtest._anchor_block_ci:188-206
"""... n is small + overlapping -> this is the honest arbiter, not a t-stat."""
s = [diffs[rnd.randrange(n)] for _ in range(n)]        # iid resample of single anchors
se = (sum((d - point) ** 2 for d in diffs) / (n - 1)) ** 0.5 / (n ** 0.5)
"mde_80pw": round(2.8 * se, 5)
```

This resamples individual per-anchor differences **independently**, and reports the naive iid standard error. An
iid resample of an overlapping series reproduces the iid SE exactly — it corrects nothing. `book_backtest:232`
and `:251` acknowledge the overlap in caveat strings ("Monthly anchors x 365d hold => heavily overlapping =>
t-stats inflated; see bootstrap CI + MDE") and then point at a CI that has the same defect as the t-stat.

With monthly anchors and 365-day holds, adjacent differences share ~11/12 of their return window; effective
independent n is ~n/12 and the true SE is roughly **√12 ≈ 3.5× larger**. Every `clears_mde` verdict
(`pod_orthogonality.seat_test:186`) and every `frac_gt_0 ≥ 0.95` admission computed on an overlapping horizon is
anti-conservative by approximately that factor.

This is the exact failure mode already recorded in your own memory file — *"SIX checks that verified intent, not
behaviour."* The name of the function promises the correction; the body doesn't do it.

**Fix:** stationary or circular block bootstrap with L ≈ horizon ÷ anchor-spacing (≈12 for monthly/365d, ≈3 for
monthly/90d), or compute the decision statistic on non-overlapping anchors only. Then re-run every seat and pod
admission that used it. **Expect some admissions to fail.**

(For contrast, `assumption_formation._bootstrap_ci:479` resamples *anchors and takes all names within them* —
that correctly clusters cross-sectional dependence, which is a different and legitimate thing. It also does not
block across time.)

### F6 — HIGH. 22 pods searched, ~10 admitted, zero multiplicity correction on that family.

`arm_registry.PRE_REGISTRATION` is real work: one primary comparison, Bonferroni with `family_size=3`, a stated
adjusted alpha that "cannot be quietly relaxed," validity conditions that void the run rather than the result.
**Its scope is the LLM assumption-formation arms only.**

The deterministic pod program has no equivalent. 22 `*_pod.py` modules; admission via
`combined_book.pod_admission(corr_max=0.30, min_sharpe=0.20)` — two unargued constants — evaluated on full-sample
series. No pre-registered primary, no family-wise correction, no deflated Sharpe.

At a bar of standalone Sharpe > 0.20 over 22 candidates, several admissions are expected from noise alone. And
the search was not 22 single shots — the memos honestly record the repair loop: `credit_carry` was rejected as
HYG, then admitted at 0.24 after the instrument was swapped to LQD and the z-window deepened to 1990+
(`combined_book:247-251`); `cot_pod` is at `:v2` after "COT deepening REJECTED"; carry went v1→v2→per-market
after the demean lesson. Each of those is an additional specification. **The prose records them; the statistics
never see them.**

**Fix:** deflated Sharpe (Bailey–López de Prado) over the pod family with an honest count of specifications
tried, and a pre-registered primary for the deterministic book to match the one the LLM arms already have.

### F7 — HIGH. Five allocator tracks sealed in parallel re-imports the selection you removed everywhere else.

`combined_book` seals `multistrat` (equal-capital), `multistrat_rp` (risk-parity), `multistrat_mv`,
`multistrat_mvf`, and `multistrat_mvf_vt` — each documented as *"the forward ledger arbitrates all four/five
head-to-head."*

The ledger's entire power is write-once commitment to **one** prediction. Committing to five and reporting the
winner is a 5-way max-statistic; the honest reported number needs a correction the code never applies. Note that
this is the same error the ledger was built to prevent, arriving one layer up.

Compounding it, `combined_book:344-351`:

> *"validated 2013-26, floor 0.55/0.60/0.65 -> 1.52/1.54/1.55"* … and then, in `meanvar_floored_weights`:
> *"PIT/walk-forward (floor is a fixed constant; the rest uses trailing mean/var) -> sealable."*

`EQUITY_FLOOR = 0.60` was selected **after** observing three OOS Sharpes, and the function's docstring then
certifies it Goodhart-clean on the grounds that it is a constant. The numerical damage is trivial — the plateau is
3bps wide. The *reasoning pattern* is the problem: diagnose an unwelcome result ("adding proven pods degraded
OOS"), engineer a constant that removes it, then certify the fix as clean. Next time the plateau will not be 3bps
wide.

**Fix:** name one allocator as primary before the next anchor, demote the rest to secondary with a stated
correction, and justify the equity floor by argument (concentration limit, capacity, governance) rather than by
sweep.

### F8 — MEDIUM. Walk-forward is applied to the weights, not to pod membership.

`_pit_vol`, `_pit_meanvar`, `_pit_drawdown` (`combined_book:320-461`) all correctly restrict to months strictly
before the anchor. That part is clean.

But the **set of pods** being weighted was chosen by running the full history and keeping what passed. So
"9-pod OOS ~1.54, walk-forward" is a walk-forward over the *allocation*, conditional on a full-sample-selected
pod universe. `merger_arb` (deals 2001+), `cot_positioning` (2013+), `fx_carry`, `credit_carry` (1990+ z-window)
all entered the set in July 2026 after their full histories were examined; the backtest then places them in the
2013 book.

**Fix:** run pod admission itself inside the walk-forward loop — at each anchor, admit only pods whose admission
test passes on data strictly before that anchor. That number will be materially lower, and it is the only one
that answers *"would this book have existed in 2013?"*

### F9 — MEDIUM. Costs are one global constant, and are entry-side only in the equity leg.

`COST_BPS = 10.0` is used identically for a mid-cap single-stock L/S book, country ETFs, futures, credit ETFs, and
G10 FX (15.0). Real one-way costs span roughly 1–2 bps (G10 FX, ES) to 30–80 bps (mid-cap short, thin
single-country ETFs) — a ~40× range collapsed to one constant.

Worse, in the equity leg the turnover measure is a **name-set delta**:

```python
# qv_pod.rebuild_series:203-205
fl_ = len(cur["long"] - p["long"]) / len(cur["long"])
fsh = len(cur["short"] - p["short"]) / len(cur["short"])
c = (fl_ + fsh) * COST_BPS / 10000.0
```

This charges the *entry* of new names, never the *exit* of dropped ones, ignores weight drift within retained
names, and ignores that both legs rebalance. The square-root market-impact model that would fix this **already
exists** (`qv_capacity._capacity:146`, driven by real ADV from `sharadar_sep`) but lives only in the standalone
capacity study — it is not in the sealed net series that the allocator weights on and the ledger records.

**Fix:** a per-instrument cost table; charge Σ|Δw| rather than name-set delta; and fold the sqrt-impact function
into the sealed series at a **stated AUM**. Every number then carries the AUM it is true at, which is how the
platforms quote everything.

### F10 — MEDIUM. Risk is managed on unconditional correlation; the book is short a crisis.

`pod_admission` gates on unconditional ρ to the book, with `corr_max = 0.30`. The admitted set, by your own
annotations in `deterministic_multistrat_specs`:

- `merger_arb` — *"CRISIS-FRAGILE (GFC -1.09, maxDD -57%)"*
- `fx_carry` — *"Risk-ON / crisis-fragile (GFC -0.18) → NOT a hedge"*
- `credit_carry` — IG credit carry, i.e. a short-credit-spread position by construction
- `qv_factor` — value is itself a crash-beta trade (2008, 2020-03)

Four books whose unconditional ρ is low **precisely because** their dependence is concentrated in the left tail,
offset by one VIXM sleeve. Unconditional Pearson ρ is the one statistic that structurally cannot see this. It is
also the statistic that produced the reassuring "decorr ratio 0.39, every diversifier negatively correlated to
equity" result in the execution log.

The platforms do not solve this with a correlation gate. They solve it with (a) named historical stress scenarios
run as P&L, and (b) automatic drawdown stops, which are what make tail-correlated books survivable at leverage.
You have built (b) — `_dd_scaler`, `drawdown_stop_weights` — but it sits on a *parallel* track rather than in the
sealed book. You have not built (a) as a gate; per-pod crisis behaviour exists only as prose in comments.

**Fix:** `pod_admission` must additionally report ρ conditional on the worst decile of the book's own returns, and
per-pod P&L over a fixed stress panel (1998, 2000-02, 2008, 2011, 2015-08, 2018-02, 2020-03, 2022). Most of these
numbers exist in the comments already; they need to be a gate, not a note. `copula.py` sits unused in the product
engine and is the right tool for the tail-dependence half.

### F11 — MEDIUM. There is no factor risk model at the book level. **[RESOLVED 2026-08-02]**

> **RESOLVED.** `app/evals/risk_model.py` is the stack's first covariance estimate: a PIT factor model
> `Σ = B F B' + D` (market + sector dummies + 5 PCA factors on the residual), estimated on the
> `sharadar_sep` daily panel, numpy only. The N×N matrix is never formed — `w'Σw` is evaluated as
> `(B'w)'F(B'w) + Σdᵢwᵢ²`, O(NK) — which is what makes it tractable at ~3,400 names on ~344
> observations and answers the "PIT covariance-inversion blow-up" that `combined_book:410` cited as
> its reason for having no risk model. Estimable at 18/18 anchors tested. Supplies `factor_exposures`
> (B'w — what the book is actually betting on), `marginal_risk`, and portfolio vol.
>
> **Caveat this memo could not have anticipated:** the risk model is retained for *reporting*, not
> allocation. The optimiser built on top of it was measured and killed — see the STATUS block in
> `path-to-elite-sharpe-v1.md` §2 and `result-construction-lever-v1.md`. F11's diagnosis (you cannot
> separate alpha from unintended factor tilt) was correct and is now fixed; the *prescription* that
> followed it into §2 of the strategy memo — optimise against that model — was tested and does not
> pay on this book.
>
> One defect the build exposed, worth recording because it is invisible without a risk model: a
> cross-sectional factor return is `f̂ = f + Mε`, so `cov(f̂)` is biased UP by exactly `M D M'` and
> charged at full weight to any portfolio aligned with a loading, on top of the diagonal idio the same
> portfolio already pays. ~0.1% of market variance at N = 3,000 but `d/8` for a sector holding 8
> names — worst exactly where a concentrated book sits. Corrected, then eigenvalue-clipped to keep F
> PSD, since a negative variance is a "risk-free" direction an optimiser levers into.

Sector-neutral + dollar-neutral is not factor-neutral. Nothing in the stack estimates the *combined book's*
exposure to market beta, size, value, momentum, quality, low-vol, or crowding — so there is no way to separate
alpha from unintended factor tilt at the level that actually gets sealed. Every platform runs a Barra/Axioma
decomposition daily and charges PMs for factor P&L specifically to stop this.

**Fix (free):** regress each sealed book's monthly series on FF5 + MOM + BAB; report residual α with t-stat and
rolling 36m betas. Same machinery as F1, applied to the book rather than the leg. This is the number a
sophisticated LP asks for first.

### F12 — LOWER, structural. The value factor is a *stale-price* value factor.

`deep_backbone._sf1_value_asof:95-118` reads `ebitda, ev, fcf, marketcap, ps, pe` off the SF1 ART row with
`datekey <= anchor`. Those ratios are computed by Sharadar **as of the report date**, not as of the anchor. Up to
a full quarter of price movement is missing from the denominator.

This is PIT-safe — there is no look-ahead — but it means the signal is a blend of value and one-quarter price
reversal, and it will not behave like a value factor built with anchor-date prices. A name that fell 35% since
its last filing still scores as expensive and gets shorted.

**Fix:** recompute yields as `PIT fundamental numerator ÷ anchor-date market cap`. You have both pieces.

---

## §2 — What a platform risk committee would say

Mapped against how Millennium / Citadel / DE Shaw / Bridgewater actually operate:

| Dimension | Platform standard | This stack | Verdict |
|---|---|---|---|
| **Research hygiene / pre-registration** | Informal; rarely sealed | Sealed, hashed, provenance-guarded, null-floored | **Ahead of the industry.** Genuinely. |
| **Killing your own results** | Enforced by the stop, not by culture | Enforced by culture, repeatedly demonstrated | **Ahead.** |
| **Alpha vs. factor attribution** | Barra/Axioma daily; PMs are charged factor P&L | Instrument built, never pointed at the book (F1, F11) | **Critical gap.** |
| **Friction realism** | Per-name borrow, impact curves, financing, quoted at an AUM | One 10bps constant, no borrow, entry-side only (F4, F9) | **Critical gap.** |
| **Tail / stress risk** | Named scenarios + conditional correlation + automatic stops | Unconditional ρ gate; stops exist but on a side track (F10) | **Serious gap.** |
| **Statistical discipline on the search** | Weak at platforms too, but capital allocation is the correction | 22 pods, no multiplicity correction, overlap uncorrected (F5, F6) | **Gap — and you hold yourself to a higher bar elsewhere.** |
| **Data** | I/B/E/S, OptionMetrics, tick, alt-data at $1.6M/yr | FMP + Sharadar + free EDGAR/FRED/COT | **Structurally behind; correctly diagnosed and correctly refused.** |
| **Capacity** | $10B+ per platform strategy | ~$1–5B mid-cap band, decaying (`qv_capacity` A3) | **Fine, and an advantage below $100M.** |
| **Execution / financing** | 5–10× gross on PB financing; internalization | 1.5–2.5× assumed, retail-constrained | **Correctly bounded in the memo.** |

The uncomfortable summary: **the research process is better than a platform's; the risk and friction engineering
is well short of one.** That asymmetry is unusual, and it is diagnostic — it says the program has been optimizing
the part that is intellectually satisfying (falsification discipline) over the part that is tedious and
determines whether the number is real (borrow, impact, tails, factor attribution).

---

## §3 — The futuristic lens: what earns money 2026–2035, and where this stack sits

**1. Factor premia don't decay to zero — they decay to *fees*.** McLean–Pontiff's −58% post-publication is cited
in your own playbook. The forward truth is stronger: anything expressible as a public factor gets replicated at
5–20bps in an ETF or a direct-indexing overlay, and increasingly gets *tax-alpha* stapled to it that a fund
structure cannot match. This makes F1 an existential question rather than an academic one. A book whose equity
leg is HML+RMW has a shelf life set by fee compression, not by alpha decay.

**2. The one genuinely new axis available at your budget is LLM-as-*extractor*, not LLM-as-*forecaster*.** This is
where I'd put every marginal research dollar, and it is the one place a small operator has a *cost advantage over
Millennium* — they pay analysts and vendors to build panels you can build for an API bill.

The distinction is load-bearing and cleaner than the memos currently draw it:

- **Admissible and backtestable:** extracting *facts stated in a document* — 10-K/10-Q footnote structure,
  segment reconciliations, 8-K item-level event typing, DEFM14A/S-4 deal terms, going-concern and covenant
  language, transcript Q&A non-answer rates, supplier/customer concentration disclosures, regulatory docket
  outcomes, clinical/patent filings. The output is a **panel**, and a panel is backtestable exactly like any
  other data, provided extraction is gated to the filing text with a hard as-of and the leakage tier is run on it.
- **Not backtestable:** extracting the model's *judgment about the future*. Your own cutoff-trap finding
  (lookahead is real and scales with model size) already kills this, and correctly.

You have most of this machinery: `risk_factors_engine`, `opportunities_engine`, `transcript_extraction`,
`segment_engine`, the `merger_pod` EDGAR deal parser, and — critically — `process_gates` P1 leakage, which is the
right instrument. **Point P1 at extraction panels, not just at evidence packs.** That converts a five-figure
alt-data budget into an API bill and produces genuinely new, genuinely orthogonal columns.

**3. Capacity inverts into a moat below ~$100M.** Everything above ~$1B competes head-on with platforms.
Everything below ~$100M can hold what platforms structurally *cannot*: micro/small-cap, illiquid, event-driven,
positions capped at $10–50M. Your own `qv_capacity` A1 shows the edge decaying small→large — the correct response
is to **lean into** the capacity-constrained tail rather than sand it off with cap-weighting. But this only works
once F4 and F9 are real: the "edge" in the small-cap tail and the friction you didn't model are the same object.

**4. Regime non-stationarity is a risk-management problem, not a forecasting problem.** 2010–2021 and 2022–
are different monetary regimes. Every pod validated across 1990–2026 with a single parameterization is implicitly
claiming stationarity. The platforms don't predict regimes; they cut capital fast. Your answer should be the
drawdown stop you already wrote (`_dd_scaler`), promoted from a parallel track into the sealed book — not a
regime model.

**5. What to keep refusing.** Intraday/stat-arb/market-making (correctly rejected — infrastructure, not signal);
crypto stat-arb (same infra problem plus counterparty risk); "AI picks stocks" retail products (no defensible
record, and the record is your actual asset); alt-data at $50k+/dataset (priced out and crowded). All four of
these are already correctly refused in the playbook. Keep refusing them.

**6. The blunt forward statement.** After F2–F5, F9 and honest borrow, my expectation is that the equity leg lands
somewhere in the **0.7–1.1 Sharpe** band rather than 1.64, and that F1 then shows most of what remains is
purchasable HML+RMW. *That is a fine outcome*, because your playbook's own Part 4 already found the real asset:
**a verifiable, leak-proof, forward-sealed calibration record.** Nobody in asset management has one. It is worth
more than 0.3 of Sharpe, and it is the thing that cannot be replicated by a competitor with more data.

Which reframes every finding above. **F2, F3 and F5 are not research bugs — they are product bugs.** They are
exactly what a sophisticated reader would find when auditing a methodology you are publishing as your credibility
asset. Better you find them.

---

## §4 — Prioritized actions (impact × cheapness)

| # | Action | Cost | Why first |
|---|---|---|---|
| 1 | Run `regress_on_ff` on `qv_pod.net_return_series()` and on each sealed multistrat track (F1, F11) | ~1 afternoon | Answers whether there is any alpha at all. Everything else is conditional on it. |
| 2 | Delete realized-return winsorization from all three paths; re-quote every affected number (F2) | ~1 afternoon | Removes a look-ahead that inflates every equity Sharpe. The delta *is* a finding. |
| 3 | Replace `_anchor_block_ci` with a stationary block bootstrap; re-run every `clears_mde` decision (F5) | ~1 day | Some admissions will fail. Better now than in public. |
| 4 | Add exit-side delisting returns from Sharadar `ACTIONS`; re-quote QV (F3) | ~1 day | Retires an overstated docstring that is load-bearing for the whole panel's credibility. |
| 5 | Add a borrow-cost model (3-tier by cap × short interest) + a hard-to-borrow exclusion; run `ftd_pod`'s long-vs-short attribution on QV (F4) | ~2 days | Tests whether the edge is in names you can actually short. |
| 6 | Pre-register ONE allocator as primary before the next anchor; demote the rest with a stated correction; justify `EQUITY_FLOOR` by argument (F7) | ~hours | Restores the ledger's core property. Cheapest item on the list. |
| 7 | Fold the sqrt-impact model into the sealed net series at a stated AUM; per-instrument cost table; charge Σ\|Δw\| (F9) | ~2 days | Every number then carries the AUM it is true at. |
| 8 | Walk-forward pod *admission*, not just weights (F8) | ~2 days | The only number that answers "would this book have existed in 2013?" |
| 9 | Tail-conditional ρ + fixed historical stress panel in `pod_admission`; promote drawdown stops into the sealed book (F10) | ~3 days | The book currently holds four crisis-fragile pods behind an unconditional-ρ gate. |
| 10 | Deflated Sharpe over the pod family with an honest specification count (F6) | ~1 day | Makes the search cost visible in the statistics, not only in the prose. |
| 11 | Point `process_gates` P1 leakage at **extraction panels**; build one LLM-extracted panel end-to-end as a pod (§3.2) | weeks | The only genuinely new orthogonal axis available at this budget. |

Items 1–6 are roughly one week and will change the headline numbers. Do them before any new pod.

---

## §5 — The one-paragraph verdict

The research *process* here is better than what most institutional quant shops run — sealed forward commitments,
a measured null floor, real pre-registration, and a demonstrated habit of killing your own findings. The research
*result* is not yet established, because the four things that determine whether a backtested Sharpe is real —
factor attribution, implementable frictions (borrow and impact), exit-side survivorship, and dependence-corrected
inference — are the four areas with the largest gaps, and three of them (F1, F4, F5) have the instrument already
built and simply never pointed at the flagship book. My estimate is that honest treatment moves the equity leg
from ~1.64 into the 0.7–1.1 band and leaves an open question about whether the residual is anything other than
purchasable HML+RMW. That would not be a failure of the program; it would be the program working, and it
strengthens rather than weakens the strategic conclusion the playbook already reached — that the defensible asset
is the **verifiable record**, not the Sharpe. Fix the measurement first, because the record is only worth what its
methodology survives.
