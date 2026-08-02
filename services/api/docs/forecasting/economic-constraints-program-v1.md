# Economic constraints for the expectations inversion — design program v1

**Status:** design only, nothing implemented, nothing committed.
**Date:** 2026-08-01
**Target:** `app/engines/expectations/expectations_inversion.py` (the under-determined multi-driver solve).
**Author's posture:** every quantitative claim below was measured on prod read-only via the Fly ssh pipe. Where I could not verify a thing, I say so. Several of the constraints requested in the brief **did not survive measurement** and are recommended against; that is the most useful output of this document.

---

> **STATUS NOTE 2026-08-02 — read before §0.** Phase 0 was built and its two input
> repairs (**A** `margin_start` → latest FY, **B** operating NWC) are **LIVE in
> prod**. C4 (the reinvestment identity) was built, arbitrated against outcomes and
> is **NOT enabled** (see §2.4). Three claims in this document have been overtaken
> by measurement and carry dated notes below: the **AVGO reframing** in §0, the
> **"Phase 0 may close a large share of the over-attribution"** expectation in §0/§5,
> the **TTM-margin recommendation** in §5, and the **power of the `xe_iter_context`
> panel** in §6.3. The document's central negative results — C3 measurably false,
> TAM not obtainable, unit economics not obtainable, margins sticky not
> mean-reverting — all **stand**. Index:
> [`HANDOVER-2026-08-01.md`](HANDOVER-2026-08-01.md) §2.

## 0. Executive summary — read this if you read nothing else

**The data verdict, up front:**

| Constraint | Verdict | Basis |
|---|---|---|
| Terminal margin bounded by industry structure | **(b) derivable, with heavy hygiene** | `sharadar_sf1` 1.55M rows, 17.8k tickers, 1992–2026, 12.2k delisted → survivorship-free |
| Revenue growth bounded by industry demand pool × share | **(b) derivable but ECONOMICALLY WEAK** | pool is listed-US-only; is not TAM; taxonomy degenerate for global firms |
| True addressable market (TAM) | **(d) NOT OBTAINABLE** — and not worth buying | see §3.3 |
| Competitive structure (HHI, entry, pricing power) | **(b) derivable as a *listed-revenue* HHI only**; true structure is **(d)** | §3.4 |
| "Share gains cost margin" consistency | **REJECT — measured FALSE** | corr = **0.0013**, n = 41,103 (§3.5) |
| Unit economics / cost curves | **(d) not obtainable** at any sane price | §3.6 |

**The bigger finding: the brief's premise is only partly right.** The document was commissioned on the theory that premium leaks to whichever driver has the looser prior. That is true as far as it goes, but it is *not the dominant cause* of the over-attribution to growth. Two upstream **input defects** — not the prior tie-break — put the solve in a hole that growth then has to climb out of:

1. **`margin_start` is systematically too low.** The inversion starts the margin glide at `ebitda_margin_avg`, a recency-weighted average over up to 5 fiscal years (`forward_model.py:541-573`, weights `[1,1,1,2,3]/8`). Measured against current TTM margin over the 103-name `xe_coverable` universe (n=91 matched): **median −2.70pp, mean −7.65pp, p90 −19.58pp; the engine understates margin for 76.9% of names and by more than 5pp for 42.9%.** AVGO: engine 37.6% vs actual TTM 56.2% (−18.6pp). NVDA: 54.1% vs 76.1% (−22.0pp).
2. **`nwc_delta_approx` is a noise term pinned at its clamp.** It is a *one-year* balance-sheet delta, `AssetsCurrent − LiabilitiesCurrent` (`forward_model.py:372,375`, `:685-694`) — a series that **includes cash and short-term debt**, so a debt paydown or an equity raise registers as a permanent working-capital drag. Measured: **24.2% of 99 names sit at exactly 0.100** (the extractor's own clamp ceiling), and **38.4% exceed 0.05**, the inversion's internal clamp — i.e. for well over a third of the universe this term is a saturated constant, applying a perpetual 5%-of-revenue FCF drag.

This reframes AVGO entirely. The brief records AVGO as "solved with margin falling 37.6% → 34.4% while revenue compounds 46%/yr — backwards for that business." It is not that the solver chose a falling margin. **The starting margin was wrong by 18.6pp and the FCF was being drained by a saturated noise term.** The solver was handed an impoverished cash-flow engine and the only lever that could reach a $1.87T market cap was growth.

> **SUPERSEDED 2026-08-02 — the AVGO reframing did not survive the repair.** Both
> input defects were fixed and enabled in prod (A + B), and AVGO **still implies
> 36.4% 5y revenue CAGR against 7.6% consensus**; PANW still implies 44.5% against
> 14.7%. Going further to a TTM `margin_start` lifts AVGO's starting margin by only
> +3.4pp (44.2% TTM vs 40.8% latest FY) and improves its gap 27.6 → 26.4pp
> ([`xe-lam-and-ttm-investigation-2026-08-01.md`](xe-lam-and-ttm-investigation-2026-08-01.md) §2).
> Six causes have now been measured against the tail — `margin_start`, operating
> NWC, the reinvestment identity, the fade parameter `lam`, the prior widths, TTM
> margins — and **none** account for it. D1/D2 were real input bugs and worth
> fixing; they were not the reason AVGO's price needs implausible growth.

**Therefore: do not build economic constraints first.** If you impose an industry margin ceiling on top of a margin path that starts 19pp too low, you will calibrate the ceiling to absorb an input bug and you will have rebuilt the fitted-constant failure exactly. Phase 0 (input repair, §5) is a prerequisite, uses only data already in prod, and is independently falsifiable.

**What survives as genuinely economic and genuinely available:** a *terminal margin* feasible band from the survivorship-free cross-industry margin distribution, and an *identity* constraint tying growth to reinvestment (both §2). The share-of-market constraint is demotable to a soft, wide, diagnostic-only prior. The "share costs margin" coupling should be **dropped**, not softened — it is a plausible-sounding view that the data contradicts.

---

## 1. The defect, restated precisely

`_solve_regularized` (`expectations_inversion.py:177-239`) minimises `½Σ((xᵢ−μᵢ)/σᵢ)²` subject to `implied_price(x) = spot`. The KKT step is

```
xᵢ = μᵢ + ν·σᵢ²·Jᵢ ,   ν = (r − Σ Jⱼ(μⱼ − xⱼ)) / Σ σⱼ²Jⱼ²
```

Deviation from prior is allocated **∝ σᵢ² · Jᵢ** — prior variance times price-sensitivity. Since `σ` is set at `:304-305` as

```python
mu    = {"g0": g0_mu, "lam": 0.25, "mstar": mstar_mu, "T": 5.0}
sigma = {"g0": max(0.02, g0_sd), "lam": 0.25, "mstar": max(0.02, mstar_sd), "T": 3.0}
```

the split between growth and margin is decided by `g0_sd` vs `mstar_sd` — measured at ~0.06 vs ~0.05. Those two numbers carry the entire economic content of the tie-break, and they encode none. Confirmed by the brief's own measurement: `solve.capped_at_bound` is False for 20/20 names, so **no bound binds** — the allocation is purely the σ² ratio.

Three separate things are wrong and they must not be conflated:

| # | Defect | Nature | Fix class |
|---|---|---|---|
| D1 | `margin_start` stale by a median 2.7pp / p90 19.6pp | **input bug** | Phase 0, free |
| D2 | `nwc_delta_approx` saturated at clamp for 24–38% of names | **input bug** | Phase 0, free |
| D3 | Growth/margin split decided by σ² ratio, no economics | **model design** | Phases 1–2 |

The brief measured D3 and inferred it caused the symptom. D1+D2 are *also* present and are plausibly larger. §6 gives the ablation that decides between them — and it must be run before anything in §2 is built.

---

## 2. Model design

### 2.0 How constraints should enter — the general answer

Three mechanisms, and the choice matters more than the constraint content:

**(A) Hard bound on a driver.** `_BOUNDS` (`:59-64`) already does this. Cheap, but it interacts badly with the existing bound machinery: the solver treats a bound hit as `capped_at_bound`, degrades to `g0_bisection`, and the renderer then suppresses margin lines (`multi_driver` gate at `:556`). **Adding hard bounds will convert converged multi-driver solves into one-sided bound reads and silently reduce the information the LA receives.** Use sparingly.

**(B) Penalty / prior reshaping.** Change `μ` and `σ` — the constraint enters as an *economically-derived* prior rather than a cohort-statistical one. This is the natural fit: the KKT machinery already consumes `(μ, σ)` and needs no structural change. Failure mode: it is exactly the same mechanism as today, so a badly-estimated economic σ is indistinguishable from the badly-estimated statistical σ we are replacing. The gain is only real if the economic estimate is *better*, which §6 must demonstrate, not assume.

**(C) Feasible region / equality identity.** Add a constraint that must hold *between* drivers, e.g. a reinvestment identity. This genuinely reduces the dimension of the null space rather than re-weighting it, and is the only mechanism that structurally addresses under-determination. It requires extending the single-constraint KKT step to a 2-constraint KKT system — a real but bounded change (`J` becomes a 2×4 Jacobian, `ν` a 2-vector, solved by a 2×2 linear system).

**Recommendation: (C) for the one identity that is a fact, (B) for the margin band, and avoid (A) except as an outer sanity rail.** Do not use (A) for the growth constraint — see §2.2 failure modes.

---

### 2.1 Constraint C1 — terminal margin inside a survivorship-free structural band

**Economic claim:** steady-state EBITDA margin is a property of industry structure and is bounded above by what any firm in that industry has ever sustained.

**Mathematical form (mechanism B):** replace the current `mstar` prior

```python
mstar_mu = margin_now + md_prior["mean"];  mstar_sd = md_prior["sd"] or 0.05
```

with a band derived from the industry's realised margin distribution:

- `m_hi(ind)` = the industry's high-margin quantile (see calibration below)
- `m_lo(ind)` = the industry's low-margin quantile
- `μ_mstar = clip(margin_now_TTM, m_lo, m_hi)` — anchored on the firm's *current* margin, not a stale average, and not on the industry median
- `σ_mstar = κ · (m_hi − m_lo)` — the band width *is* the uncertainty; wide-band industries (Biotech, Software) get a loose prior, narrow-band industries (Grocery, Airlines) get a tight one

This is the substantive improvement over the status quo: today `σ_mstar` is ~0.05 for everyone regardless of whether the industry's margin structure is tight or loose.

**Why anchor on current margin rather than industry median — measured.** I tested whether margins mean-revert, on a USD-only, revenue > $50M, sane-margin annual panel (79,012 firm-years, 2005–2025):

> **TEST A, margin persistence, n = 41,164 five-year pairs**
> firms starting ≥40% EBITDA margin (n=6,070): median 53.4% → **48.4%** five years later
> firms starting 0–10% (n=9,949): median 6.0% → **6.9%**

Margins are **sticky, not mean-reverting** — a firm at 53% gives back ~5pp over five years, and a firm at 6% stays at 6%. Any constraint that pulls terminal margin toward the industry median would be *wrong*, and would introduce a fresh bias in the opposite direction. The band must be a **containment rail, not an attractor**.

**Failure modes:**

- **F1.1 — the band is a period artifact, not a structure.** This is the fitted-constant failure in new clothes and I measured it. Estimating each industry's p95 margin ceiling in-sample (2005–2015) and testing out-of-sample (2016–2025), across 132 industries with ≥40 obs each:

  > **TEST B: median out-of-sample breach rate 6.0%** against a 5% nominal — well calibrated *on the median*.
  > But the tail is bad: **Railroads 40.2% breach** (ceiling 41.4%), Beverages–Wineries 38.6%, Gambling 38.2%, Pollution & Treatment Controls 30.8%, **Auto Manufacturers 27.9%**.

  Interpretation: for most industries a historical margin ceiling generalises. For industries that underwent a genuine structural shift (rail precision-scheduled railroading; auto mix shift to trucks/EV credits), the historical ceiling is a *description of the old regime* and the constraint would have suppressed a real re-rating. **Mitigation:** never a hard bound (mechanism A) — a wide soft band with an explicit `structural_break` diagnostic when the firm's current margin already exceeds the band, in which case the band is *widened to admit it* and the name is flagged, never clipped. A constraint that would have called a firm's own realised margin infeasible is a broken constraint.
- **F1.2 — industry taxonomy is the weak link.** Sharadar's 152 industries put AAPL at **99.3% of "Consumer Electronics"** ($451.4B of a $454.5B pool, n=11). A "band" estimated from an industry whose distribution is one firm is that firm's own margin echoed back. Mitigation: require `n_firms ≥ 20` and `max_firm_share ≤ 0.5` before the industry band is used; fall back to SIC-2 (438 SIC codes available) then sector, with σ inflation at each fallback — the same fallback-with-SD-inflation pattern `base_rate_engine.get_prior` already uses (`:418-421`). Reuse it; do not invent a second one.
- **F1.3 — EBITDA margin is not comparable across industries.** Capital intensity means a 20% EBITDA margin in software and in rail describe different economics. Because the constraint is *within-industry*, this is mostly neutralised — but only if the industry assignment is right, which loops back to F1.2.

---

### 2.2 Constraint C2 — revenue growth bounded by demand pool × plausible share

**Economic claim:** a firm cannot grow faster than its market for long without taking implausible share.

**This is the constraint the brief most doubted, and the doubt is justified.** It is *derivable* but *weak*, for four independent reasons, three of which I measured.

**Data construction:** industry revenue pool `P(ind, y) = Σ revenue` over `sharadar_sf1` firms in the industry, then firm share `s = rev / P`. Implied 5y revenue CAGR then implies a terminal share `s₅`; constrain `s₅` to a plausible range.

**Measured problem 1 — the pool is currency-contaminated and cannot be repaired today.** Raw pools are nonsense: Semiconductors = **$102,864B**, Consumer Electronics = $38,213B, Beverages = $3,850B. Cause: `sharadar_tickers.currency` shows 1,013 non-USD tickers (TWD, CNY, CAD, EUR, JPY, KRW…) reporting in local units. TSM appears with revenue 4,103.9 (TWD billions). Filtering to `currency='USD'` gives a *sane* Semiconductors pool of **$678.1B** — which matches reality — but at the cost of **dropping TSM, ASX and UMC from the semiconductor pool entirely**. The fix is FX conversion; **`fx_rates` is empty (0 rows)** and historical FX for a 2005–2025 panel is not present anywhere in prod. So the pool is either wrong (unfiltered) or materially incomplete (USD-only). This is precisely the data-hygiene mirage pattern: the unfiltered version would have produced beautiful, entirely fictitious "share" numbers.

**Measured problem 2 — the constraint barely binds when honestly calibrated.** Firm 5y revenue CAGR minus its own industry pool's 5y CAGR, USD-only clean panel, n = 41,164:

> **TEST D:** p50 **+1.6pp**, p75 **+8.1pp**, p90 **+16.3pp**, p95 **+23.5pp**, p99 **+41.3pp**

Outgrowing your industry by 16pp/yr for five years is a p90 event, not an impossibility. A constraint honestly calibrated at, say, p95 would permit industry growth + 23.5pp. For PANW (44.5% implied vs 14.7% consensus, in an industry pool growing double digits) that is a *non-binding* constraint. To make it bind on PANW you would have to set the threshold near p50 — which the data says is wrong, and which is a fitted constant chosen to produce a desired answer. **That is the trap this whole program exists to avoid.**

**Measured problem 3 — M&A.** Sharadar has no organic/inorganic revenue split, and neither does `company_facts`. AVGO's revenue history is an acquisition roll-up (VMware, Broadcom/Avago, CA, Symantec). Its "share gain" is purchased, not competed for, and an organic-share constraint applied to it is category-confused. No available data distinguishes the two.

**Problem 4 — the pool is not the market.** Listed-US-only revenue excludes private companies, foreign competitors, and adjacent substitutes. For SHOP (2.83% of "Software – Application") the denominator is an arbitrary basket, not the commerce market it actually addresses.

**Verdict on C2: demote it.** Do not implement it as a binding constraint. Implement it as a **diagnostic only** — compute `implied terminal share` and surface it to the LA and the brief as a legibility artifact ("this price implies PANW reaches X% of listed infrastructure-software revenue"). That is genuinely useful for conviction formation, costs nothing, cannot bias the solve, and is honest about its denominator. Promote to a constraint only if FX-converted global pools are sourced (§3.2).

**Failure modes if implemented anyway:** the taxonomy problem (F1.2) applies with full force to the denominator; share > 100% is achievable for firms mis-assigned to a narrow industry; and pool growth is inflated by new listings entering the pool, so `firm − pool` excess is biased downward by an unknown amount (my p50 of +1.6pp is probably ~0 after correcting for entry, but I cannot measure the correction with what is in prod).

---

### 2.3 Constraint C3 — "share gains cost margin": **REJECT, measured false**

The brief asks for a consistency constraint on the grounds that "share gains usually cost margin". I tested it on the clean panel:

> **TEST C: corr(Δ share over 5y, Δ EBITDA margin over 5y) = 0.0013, n = 41,103**
> share **gainers** (+1pp or more, n=6,527): median Δmargin **+0.60pp**
> share **losers** (−1pp or more, n=4,861): median Δmargin **+0.50pp**

The correlation is zero to three decimal places, and the point estimate runs *mildly the wrong way* — share gainers improve margin slightly more than share losers. The proposed coupling is not a fact about the world; it is a plausible-sounding intuition (price war / discounting) that the cross-section does not support, presumably because share is also gained by product superiority, scale economies, and acquisition, which raise margin.

**This is the single most important negative result in this document.** Implementing C3 would have taken a *view* — "growth must be paid for in margin" — dressed it as an economic constraint, and hard-wired it into every valuation the engine produces. It would have been invisible, because it would have "fixed" the AVGO symptom (forcing margin up when growth is high) for entirely the wrong reason. **Do not build it.** If someone later wants a growth/margin coupling, the burden is a *conditional* version (within-industry, within-growth-regime) that clears a pre-registered significance bar — not a global constant.

---

### 2.4 Constraint C4 — the reinvestment identity (the one that is actually free and actually a fact)

> **MEASURED 2026-08-01 — built, arbitrated against outcomes, NOT ENABLED.**
> See [`fixc-outcome-arbitration-results.md`](fixc-outcome-arbitration-results.md).
> The identity survives; the v1 implementation does not. Charging Δrevenue/`s2c`
> inside `implied_price` makes the price **hump-shaped in `g0` and eventually
> negative**, destroying invertibility on **238 of 736** panel cells (−32%,
> uniform across nine anchors) — failure condition §6.4 #2, in a worse form than
> anticipated (solves are removed, not degraded to bound reads).
> **The dominant cause is the terminal**: the Gordon leg capitalises year-5 FCF at
> ~11–13× while that FCF still carries the *year-5 growth* reinvestment, so a
> transitional burden is capitalised into perpetuity (~70% of the price gap on
> ADI). It must be charged `g_term / ROIC` instead. The cap this section itself
> mandates — "so the identity cannot make growth impossible" — was **not
> implemented**, and that omission is precisely what went wrong.
> The `[0.2, 12.0]` `s2c` band is also too permissive: ELV passes it at 2.57 yet
> breaks, because a 6.3%-margin health insurer's revenue is not convertible to
> capital at all. Gate on margin as well as `s2c`.
> Failure condition §6.4 #6 also fired: **no improvement on the outcome panel** —
> though honestly, the panel had no power to show one (neither arm predicts).

The genuinely economic constraint hiding in plain sight is an **accounting identity**, not an empirical regularity, and it is therefore immune to both the fitted-constant risk and the encoded-view risk:

```
g  =  reinvestment_rate × ROIC
```

Growth must be *paid for* out of reinvested capital. The current model has capex and ΔNWC as **fixed fractions of revenue** (`ctx.capex`, `ctx.nwc`, constant for all t at `:117`) that are *completely decoupled from `g0`*. This is the mechanical reason growth is a free lunch in the solve: **the solver can raise `g0` arbitrarily without paying anything for it.** Every incremental point of growth arrives with zero incremental investment. That, not the σ² ratio, is the deepest structural defect.

**Mathematical form (mechanism C — a second constraint, not a prior):**

```
capexₜ + nwcₜ  ≥  g_t / ROIC_sustainable
```

i.e. make the reinvestment burden a function of the solved growth path rather than a constant. Implemented as a second equality/inequality in the KKT system, or — simpler and probably sufficient for v1 — make `ctx.capex` and `ctx.nwc` *functions of `g_t`* inside `implied_price`, which requires **no change to the solver at all**, only to the projection. The Jacobian is computed by finite differences (`:197-202`) so it picks the coupling up automatically.

**Data:** `hist_roic` is already produced by `_extract_historical` and already consumed by `forward_model._project_scenario`. `roic_fade` cohort priors already exist in `base_rate_cohorts` (2,961 cells at h=1, 1,254 at h=5). **Everything needed is in prod today.** This is the highest-value, lowest-risk item in the entire program.

**Failure modes:** ROIC is badly defined for asset-light firms with large intangibles (the software cohort will show implausible ROIC and thus implausibly cheap growth); `hist_roic` inherits any `company_facts` quality problems; and a poorly-estimated `ROIC_sustainable` becomes a new fitted constant. Mitigation: use the existing cohort `roic_fade` machinery rather than a new constant, and cap the reinvestment burden so the identity cannot make growth *impossible* (a hard identity on a firm with mismeasured ROIC would drive implied growth to zero, replacing a bullish bias with a bearish one — cf. the +50pp→−36pp overshoot recorded in `lead-analyst-remediation-plan-v1.md`).

---

## 3. Data sourcing audit

All row counts and coverage figures below were read from prod (Neon, via `fly ssh console -a api-morning-silence-6501`), read-only, 2026-08-01.

### 3.1 What exists — verified

| Asset | Verified state | Use |
|---|---|---|
| **`sharadar_sf1`** | **1,546,956 rows**; dims ART 683,563 / ARQ 676,858 / ARY 186,535; **1992-12-31 → 2026-12-31**; **17,801 tickers**; has `revenue, ebitda, ebitdamargin, opinc, capex, fcf, marketcap, roic, roe, netdebt` | C1 margin bands; the whole empirical panel |
| **`sharadar_tickers`** | 17,766 rows; **12,244 delisted (69%) → survivorship-free**; **152 industries**, 11 sectors, **438 SIC codes**; `currency` present | industry assignment; hygiene filters |
| **`base_rate_cohorts`** | 26,194 cells; metrics `rev_cagr, margin_delta, roic_fade, multiple_fade, fwd_rel_return`; horizons 1/3/5/10; **PIT vintages** as `source='xbrl@YYYY-MM-DD'`; mean n per cell **15–31** | current priors; ROIC fade for C4 |
| **`consensus_estimates`** | 65,432 rows, **626 symbols**, `period_type='annual'`, `period_end` **2021→2031** | the **yardstick** (§6), never a prior |
| **`company_facts`** | 10.47M rows (+16.77M canonical) | current extractor source; D1/D2 repair |
| **`xe_iter_context`** | **794 rows, 96 symbols, anchors 2017-01-03 → 2025-01-02**, `inversion_json`, `spot`, and **`realized_180d` + `realized_365d` populated on all 794** | **the validation panel** (§6) |
| **`company_segments`** | 13,409 rows, **202 symbols**, 2010→2026 | segment revenue only |
| **`market_price_daily`** | 2.3M+ rows | spot, already used |

### 3.2 Gaps — verified absent

| Need | Verdict | Evidence |
|---|---|---|
| **FX rates** (to build a global revenue pool) | **(d) absent in prod** | **`fx_rates` has 0 rows.** No historical FX series anywhere. `fx_short_rates` is G10 *rates*, not spot FX levels. Sourcing is (c): FRED has major pairs free (`DEXJPUS`, `DEXTAUS` etc.) and `macro_fred_series` (266,091 rows) already ingests FRED — so this is a **cheap (c)→(b) conversion** if C2 is ever promoted. |
| **Segment operating margin** | **(d) effectively absent** | `company_segments` has 13,409 rows but **only 46 have `operating_income`** (0.3%). Segment-level margin constraints are not on the table. |
| **Industry mapping for segments** | **(b) but thin** | `segment_industry_map`: 401 rows, **51 symbols**, 11 industries. |
| **Organic vs inorganic revenue** | **(d) not obtainable** | Neither Sharadar nor `company_facts` splits it. Blocks any honest share-gain constraint (§2.2 problem 3). |

### 3.3 TAM — **(d) not obtainable, and I recommend not buying it**

There is **no TAM object anywhere in the repo**: a grep across `app/engines/` for `tam`, `addressable`, `market_share`, `herfindahl`, `industry_revenue` returns only *prompt strings* inside `analyst_tools.py` (`:1139`, `:3836`, `:4886`, `:5893`, `:5989`, `:6852`) — i.e. the LLM is asked about market share, nothing computes it. The only HHI in the codebase is **portfolio** concentration (`portfolio_xray.py:398`), not industry.

External TAM providers (Gartner, IDC, Euromonitor, Grand View, Statista) are real but:
- **Licensing is per-report and per-seat**, typically $5k–$50k/yr for anything with breadth, and redistribution (which is what an investor-facing product does) is usually *prohibited* by the licence — a compliance problem, not just a cost problem.
- **The numbers are analyst opinions**, not measurements. They disagree wildly between vendors and are revised heavily. Anchoring a "factual" economic constraint on a vendor's forecast reintroduces exactly the circularity the brief rules out for LLM-formed assumptions — it is someone else's judgment wearing a number's clothes.
- **Definitional mismatch.** Vendor TAM is defined per market ("cloud security"), the engine needs it per *reporting entity*, and firms span markets. The mapping layer would itself be a judgment call.

**Recommendation: do not source TAM.** The listed-revenue pool (§2.2) is an honest, reproducible, survivorship-free proxy whose limitations are *known and statable*; a purchased TAM is an unfalsifiable number with a licence attached. Ship the proxy as a diagnostic, label the denominator precisely, and stop.

### 3.4 Competitive structure — **(b) as listed-revenue HHI; (d) as real structure**

HHI on the USD-clean pool is computable today and is meaningful *as a description of the listed cohort*. It is **not** industry structure: it omits private and foreign competitors, and it inherits the taxonomy degeneracy (raw Semiconductors HHI computed at 0.894 purely because of the TWD contamination — a clean illustration that this number is only as good as its hygiene). Entry barriers, pricing power, switching costs, regulatory moats: **(d), not obtainable as data.** `industry_outlook` has `pricing_power` and `demand_supply_balance` fields — but it is **35 rows, one `as_of_date`, Haiku-generated** (`haiku_cost_usd` column present, `confidence_score` 0.42–0.58). Using it as a prior would be **circular** under the brief's own rule against LLM-derived bars, and it is too thin to matter regardless.

### 3.5 The share↔margin coupling — **(a) available, and it says NO**

Data was available, the test was cheap, and it falsified the hypothesis (§2.3). This is the audit working as intended.

### 3.6 Unit economics / cost curves — **(d)**

Requires per-unit volume and input-cost data (wafer starts, ASPs, feedstock). Nothing in prod. Available only per-sector from specialist vendors at high cost with the same licensing problem as TAM. Out of scope permanently.

---

## 4. What I could not verify

- **The n=86 baseline is not reproducible from a prod table.** `implied_expectations` has **0 rows** in prod — persistence is gated behind `XE_IMPLIED_BRIEF` (default `"0"`, `:69`), so the baseline was produced by running the solver live. Any validation must **re-run the solver to regenerate the baseline**, and the baseline must be *frozen to a file* before Phase 0 changes anything, or there will be nothing to compare against. **This is a prerequisite step, not a detail.**
- I did not re-run the inversion end-to-end (that is compute on the CPU-throttled worker and the brief said not to re-litigate the measurement). The D1/D2 findings are measured on the *inputs* to the solve, not on solved outputs; the ablation in §6 is what converts them into an attribution.

---

## 5. Sequencing

### Phase 0 — input repair (prerequisite; uses only (a) data; no new concepts)

Nothing in this phase is an "economic constraint". It is bug-fixing, and it must land first so that later constraints are not calibrated against a broken baseline.

0. **Freeze the baseline.** Re-run the current solver over `xe_coverable()` (103 names), persist implied 5y CAGR / terminal margin / solve method / residual to a committed fixture file. Without this there is no before-picture.
1. **Fix `margin_start`.** Use the latest TTM margin (or a 2-year weighted blend), not the 5-FY `[1,1,1,2,3]` average, as the *starting* point of the glide. The cohort average remains appropriate for the *terminal* prior; it is wrong as a starting level. Guard: keep the average as a fallback where TTM is missing or non-sane.

   > **AMENDED 2026-08-02 — shipped as latest FY, and TTM should NOT be added.**
   > Fix A uses the **latest fiscal year**, not TTM. TTM is derivable at 83%
   > coverage (86/103) via `FY + framed quarters − matched prior-year quarters`, but
   > on a three-way A/B (n=71) it buys **0.34pp** of median gap on top of fix A and
   > moves the tail counts not at all — and the sign is **adverse for the very names
   > it was proposed to fix** (PANW 24.3 → 28.2pp, LEU 27.2 → 28.8, JNJ +4.2pp).
   > Do not build A2.
   > [`xe-lam-and-ttm-investigation-2026-08-01.md`](xe-lam-and-ttm-investigation-2026-08-01.md) §2.
2. **Fix `nwc_delta_approx`.** Exclude cash and short-term debt from the working-capital definition (currently raw `AssetsCurrent − LiabilitiesCurrent`), and average over multiple years rather than taking a single-year delta. Sanity target: the fraction of names pinned at the clamp should fall from 24.2% toward zero. If it does not, the term should be set to a cohort constant rather than a per-firm noise draw.
3. **Re-measure the implied-vs-consensus gap.** This is the ablation that settles D1+D2 vs D3.

**Phase 0 is cheap, is entirely (a)-data, and may on its own close a large share of the +14.5pp over-attribution.** If it does, Phases 1–2 are much smaller than the brief anticipates. If it does not, the σ²-ratio diagnosis is vindicated and Phase 1 proceeds with a clean baseline.

> **MEASURED 2026-08-01/02 — it did not.** Phase 0 A+B, live in prod, moved the
> **aggregate** implied-vs-consensus gap median +3.85 → **+2.62pp**, `>20pp` 6 → 5,
> within-5pp 41 → 43 (n 86 → 88), with `capped_at_bound`/`unconverged` 0/0
> throughout. Real, symmetric, modest. **The >20% tail was not closed** (PANW 44.5%
> vs 14.7%, AVGO 36.4% vs 7.6%), so pre-declared failure condition §6.4 #5 did NOT
> fire. But the σ²-tie-break diagnosis is not thereby vindicated either: tightening
> the `g0` prior was measured and **relocates** the deviation into margin rather
> than removing it (`>20pp` gets **worse**, 6 → 9, when both level priors are
> treated honestly). Both baselines are frozen and committed
> (`artifacts/xe_inversion_baseline_pre_phase0.json`, `..._post_phase0_AB.json`).

### Phase 1 — the reinvestment identity (C4) (only (a)/(b) data)

Couple `capex`/`nwc` to the solved growth path via `g = reinvest × ROIC`, reusing `hist_roic` and the existing `roic_fade` cohort cells. No solver change required if implemented inside `implied_price`. This is the constraint with the best ratio of economic content to sourcing risk, because it is an **identity**, not a regularity.

### Phase 2 — the margin band (C1) (only (a)/(b) data, plus a hygiene layer)

Build the survivorship-free margin distribution from `sharadar_sf1 ⋈ sharadar_tickers` behind a **mandatory hygiene gate** (USD-only or FX-converted; `revenue > $50M`; `−1 < ebitdamargin < 0.95`; exclude `Shell Companies`; `n_firms ≥ 20`; `max_firm_share ≤ 0.5`) with the SIC-2 → sector fallback chain and SD inflation. Note this crosses an architectural line: **no engine currently reads Sharadar** (all 15 consumers are in `app/evals/`). Either promote a thin read helper into `app/engines/`, or — better for PIT discipline — precompute the industry margin bands into a small table on the `base_rate_cohorts` pattern with PIT vintages, and have the engine read only that.

### Phase 3 — share diagnostic (C2), read-only

Compute and surface implied terminal share as a legibility artifact. **Never enters the solve.** Requires the same hygiene layer as Phase 2.

### Gated on sourcing (do not start)

- FX-converted global revenue pools → only if C2 is ever to be promoted. FRED via the existing `macro_fred_series` path is the cheap route.
- TAM, competitive structure, unit economics → **recommended never**, per §3.3/§3.4/§3.6.

---

## 6. Validation

### 6.1 Why consensus is a legitimate yardstick but not a legitimate prior

The distinction is about **information flow at fit time**, and it is the same distinction that makes a held-out test set legitimate while training on it is not.

- As a **prior**, consensus enters the objective. The solved output is then a function of consensus by construction, and the consensus-independence metric (rho 0.49, 30% direction disagreement) becomes mechanically inflated — it would measure how much consensus we injected, not how much we agree. The metric would be destroyed *as a metric*.
- As a **yardstick**, consensus enters only after the solve, in an evaluation the engine cannot see. Comparing to it tests a specific, narrow claim: *"our implied path should not be absurd relative to the only other published forward view."* Agreement is not the goal — 30% direction disagreement is a **feature** and must be preserved. What we are testing is the **tail**: the 20 names implying >20% CAGR that over-attribute by +14.5pp median.

The asymmetry is preserved by a hard rule: **no consensus field may be read anywhere inside the solve path** (`_driver_priors`, `implied_price`, `_solve_regularized`). Consensus already appears in the *dual* diagnostic (`_consensus_ntm_growth`, `:367`) — that is downstream of the solve and does not contaminate it, but it means the rule needs a test, not just a convention.

### 6.2 The primary acceptance criterion (pre-registered)

Baseline (frozen in Phase 0.0), on `xe_coverable()`, implied 5y revenue CAGR minus consensus revenue CAGR:

| Statistic | Baseline | Target |
|---|---|---|
| Median gap, all names | +3.8pp | **stays in [+1pp, +6pp]** — must NOT go to 0 |
| Within 5pp | 41/86 | **≥ 41/86** (no degradation of the healthy body) |
| **Median gap, names implying >20% CAGR** | **+14.5pp** | **≤ +7pp** — the primary target |
| Count of names implying >20% CAGR | 20 | reported, not targeted |
| Direction disagreement vs street | 30% | **stays in [20%, 40%]** |
| `solve.converged` rate | ~100% | **no decrease** (guards against constraints that break the solve into bound reads) |

The median-gap guard rail matters as much as the primary target: **driving the gap to zero would mean we have rebuilt consensus**, which is a failure, not a success. This is the acceptance criterion's most important line.

### 6.3 The out-of-sample test that actually matters

`xe_iter_context` gives **794 anchored inversions across 96 symbols, anchors 2017-01-03 → 2025-01-02, with `realized_180d` and `realized_365d` populated on every row.** This is a PIT panel with outcomes and it is the only thing here that can distinguish "the implied path looks more sensible" from "the implied path is more accurate".

Pre-register on this panel: does the constrained inversion's implied growth predict realised forward return better than the unconstrained one? Paired, per-anchor, against the measured null floor. Note the standing lesson that the LLM-arm accrual work established: **process improvements must be arbitrated by outcomes, and n is small** — 96 symbols is not many, and anchors overlap, so effective n is far below 794. Report the paired statistic with an honest effective-n, not the raw count.

> **USED, AND IT COULD NOT DECIDE — 2026-08-02. Do not re-run expecting resolution.**
> The panel was used exactly as specified, twice
> ([`fixc-outcome-arbitration-results.md`](fixc-outcome-arbitration-results.md),
> [`implied-bar-ic-results.md`](implied-bar-ic-results.md)). Three limits, all measured:
> 1. **Effective n = 9 anchor cohorts**, not 794 rows — annual anchors, each sharing
>    one 365-day market window. With n=9 the smallest attainable two-sided sign-test
>    p is 0.0039 and 6/9 gives p = 0.51.
> 2. **Neither arm of the primary signal predicts anything.** `value_gap` skill is
>    −0.020 (OFF) / +0.002 (ON), both CIs straddling zero; residualised against
>    QV+momentum it is **−0.018**, CI90 [−0.080, +0.048], inside the measured null
>    band. **A panel with no baseline signal has no power to rank two versions of it.**
> 3. **The panel is survivorship-selected.** Its 96 symbols are a 2026-frozen
>    mega-cap list back-run to 2017; a survivorship-free anchor-time universe
>    attenuates the one apparently-significant effect **2.7× at matched size**.
>
> **And the null floor must be re-measured on the cells in hand.** The repo's
> recorded floor of −0.067 is panel-specific and **its sign flips** — on these cells
> the same deterministic-hash control prints **+0.056** (CI90 [+0.030, +0.084]).

### 6.4 Pre-declared failure conditions — any one of these kills the phase

1. **Median gap collapses below +1pp** → the constraints have reproduced consensus. Revert.
2. **Convergence rate falls, or `capped_at_bound` / `g0_bisection` rate rises materially** → the constraints have converted informative multi-driver solves into one-sided bound reads. This is a *silent* failure (the output still looks like a number) and must be instrumented explicitly, because `multi_driver` already gates whether margin lines are shown at all (`:556`).
3. **Direction disagreement vs street drops below 20%** → independence lost.
4. **Any industry band would clip a firm's own realised current margin** → the band is a description of a dead regime (cf. Railroads' 40.2% out-of-sample breach). Widen and flag; never clip.
5. **Phase 0 alone closes the >20% cohort gap to ≤7pp** → then the σ²-tie-break diagnosis was wrong, and Phases 1–3 must be re-justified from scratch rather than proceeding on momentum.
6. **No improvement on the `xe_iter_context` outcome panel** → the constraints made the output *prettier* without making it *better*. This is the failure mode most likely to be rationalised away; declaring it now is the point.

---

## 7. Risks

**R1 — the fitted-constant failure in new clothes.** The live precedent is explicit: a prior fitted 2026-07-06 to correct a +50pp bullish bias overshot ~78pp (`lead-analyst-remediation-plan-v1.md`, `scripts/fit_exit_mult_scales.py`), and the fitted values were never committed. Two specific re-entry points here:
- Any **quantile choice** (p90 vs p95 vs p99 for the margin band) is a free parameter. If it is chosen by looking at what makes AVGO and PANW behave, it is a fitted constant. **Mitigation: pre-register the quantile before looking at the affected names, and commit the estimation script AND its output.** The measured p95 out-of-sample breach rate of 6.0% is the honest basis for that choice; use it, and accept the industries it fails.
- The `κ` in `σ_mstar = κ·(m_hi − m_lo)`. Same problem. Pre-register or derive it from the existing SD-inflation convention.

**R2 — encoding a view as a fact. This already nearly happened.** C3 ("share gains cost margin") is intuitive, would have "worked" on the symptom, and is **false in the data** (corr 0.0013, n=41,103). Had it been implemented without measurement it would have silently imposed "growth must be paid for in margin" on every valuation. The general defence is the one applied here: **every proposed economic regularity must be measured on the survivorship-free panel before it is coded**, and the measurement must be capable of returning "no". Regularities that fail (C3) must be dropped, not weakened until they pass.

The identity constraint (C4) is the safest thing in this program precisely because it is an *identity* — `g = reinvest × ROIC` is true by construction, not by regression, so it cannot be a view. Prefer identities to regularities wherever both are available.

**R3 — hygiene mirage.** The unfiltered Semiconductors pool ($102,864B vs a true $678B) and margins of 11,760% would have flowed straight into "structural" constraints and produced confident, entirely fictitious numbers. The multibagger screen already died of this exact cause. **Any Sharadar-derived quantity must ship with its hygiene filters as committed, tested code, and with a data-quality assertion that fails loudly** — not a filter applied once in an exploratory script and then forgotten.

**R4 — taxonomy risk.** AAPL at 99.3% of "Consumer Electronics" is not an edge case; it is what happens whenever a vendor taxonomy meets a large diversified firm. The `n_firms ≥ 20 / max_firm_share ≤ 0.5` gate is a floor, not a solution.

**R5 — constraints that silently degrade the output.** Adding bounds to a solver whose failure mode is "degrade to `g0_bisection` and suppress margin reporting" can reduce delivered information while every metric still reads fine. Instrument `solve.method` and `multi_driver` rates as first-class acceptance criteria (§6.4 #2), not as debug fields.

**R6 — bias overshoot.** The last correction of a bullish bias produced a bearish one. C4 in particular can drive implied growth toward zero for firms whose ROIC is mismeasured (asset-light/intangible-heavy names). Cap the reinvestment burden and monitor the *direction* of the gap change, not just its magnitude.

**R7 — PIT discipline.** Sharadar carries `lastupdated`/`datekey`; the margin bands must be built as-of the anchor or the `xe_iter_context` backtest (anchors back to 2017) leaks. The `base_rate_cohorts` PIT-vintage pattern (`source='xbrl@YYYY-MM-DD'`) already solves this — reuse it rather than inventing a second scheme.

---

## 8. Bottom line

The rigorous version of the program as briefed — TAM-bounded growth, structure-bounded margin, and a growth/margin consistency coupling — **is not achievable**, and two of its three legs should not be attempted:

- The **consistency coupling is measurably false** and would encode a view.
- **TAM is not obtainable** as fact, and the purchasable substitutes are opinions with licences.

The **strongest achievable subset**, in priority order, is:

1. **Phase 0 — repair the two input defects** (`margin_start` stale by a p90 of 19.6pp; `nwc_delta_approx` saturated at its clamp for 24–38% of names). Free, uses only data in prod, and is quite possibly the *actual* cause of the symptom the program was commissioned to fix.
2. **C4 — the reinvestment identity.** The only proposed constraint that is an identity rather than a regularity, that removes the free-lunch structure making growth costless in the solve, and whose inputs (`hist_roic`, `roic_fade` cohorts) are already in prod.
3. **C1 — a survivorship-free margin *containment band*** (never an attractor: margins are sticky, not mean-reverting — 53.4% → 48.4% over 5y), from Sharadar behind a mandatory hygiene layer, with a documented ~6% out-of-sample breach rate and honest acknowledgement that it fails for structurally re-rating industries.
4. **C2 — share, as a read-only diagnostic**, with its denominator precisely labelled as listed-US revenue and not as a market.

That subset is materially less than the brief hoped for. It is also the part that is true.
