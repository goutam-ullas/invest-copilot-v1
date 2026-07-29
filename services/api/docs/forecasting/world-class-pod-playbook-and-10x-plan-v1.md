# World-Class Pod Playbook & the 10x Plan for Dawo's Book — v1

*Research memo · 2026-07-27 · author: forecasting/fund track*

**Purpose.** Two deliverables the fund track asked for: (1) how world-class desks actually build alpha, decomposed honestly; (2) a concrete, prioritized, staged plan to strengthen *our* book toward an order-of-magnitude better risk-adjusted return — grounded in what those desks actually do and brutally honest about what a small, EOD, no-execution-infra operation can and cannot reach. Plus a ranked data-requirements matrix and a one-paragraph verdict on the achievable ceiling.

**This memo builds on — does not redo — the E3–E7 pod search.** The prior findings (what is exhausted, the demean lesson, the admitted book, the standing data decisions) are treated as settled inputs. See the sibling memos in `docs/forecasting/` (`orthogonal-pods-research-v1.md`, `structured-real-economy-engine.md`, `options-data-feasibility-v1.md`, `analyst-desk-alpha-synthesis-v1.md`, `prop-book-operating-proposal-v1.md`) and the memory journals (`new-datasets-and-levers.md`, `next-pods-research.md`, `rejected-pods-adversarial-review.md`, `equity-pod-orthogonality-verdict.md`, `carry-pod-shipped-extension4.md`, `options-flow-pod-ingestion.md`, `prop-book-a1-portfolio-construction.md`). Two of the input memos (`new-datasets-and-levers-v1.md`, `next-pods-research-v1.md`) currently live only in the `lucid-ellis-00ce1a` worktree under `services/api/docs/forecasting/`.

> **Sourcing caveat.** These firms are private and disclose selectively. The trustworthy public numbers are annual returns / AUM / team counts (CNBC/Bloomberg-grade). Per-pod risk parameters, vol targets, and correlation levels are **not** officially published — figures below come from practitioner write-ups and are flagged where secondary. Medallion figures trace almost entirely to Zuckerman's book; AQR claims are primary (they publish).

---

## Part 1 — The World-Class Playbook, Decomposed

### 1.1 The alpha families are a short list; "hundreds of pods" is a cross-product

Across the multi-manager platforms (Millennium, Citadel, Balyasny, ExodusPoint, Point72) and the quant shops (Two Sigma, DE Shaw, RenTech, AQR), the recurring alpha **families** are a small set:

> **value · momentum/trend · carry · mean-reversion / relative-value · event & merger-arb · global-macro · statistical arbitrage · market-making / liquidity provision**

A platform is a portfolio of *approaches*, not a portfolio of unrelated inventions ([Algo Alpha](https://algoalpha.webflow.io/blog/multi-strategy-pod-shops-explained)). The disclosed strategy taxonomies make this explicit — Citadel runs five businesses (Commodities, Credit & Convertibles, Equities, Fixed Income & Macro, Global Quantitative); Balyasny five (Equities L/S, Fixed Income & Macro, Commodities, Multi-Asset Arb, Systematic — [bamfunds](https://www.bamfunds.com/our-strategies)); Millennium four-to-five (fundamental equity, equity arb, fixed income, commodities, quantitative — [peakframeworks](https://www.peakframeworks.com/post/who-are-the-major-hedge-fund-pods)).

So Millennium's **320+ investment teams** and Point72's **190+** decompose as:

```
~8 alpha families  ×  many instruments (cash equity, futures, FX, rates, credit, commodities, options)
                   ×  frequencies (tick/intraday → EOD → multi-month)
                   ×  geographies (US / Europe / APAC)
                   ×  many independent teams running the same family on different slices
                   +  heavy market-making / liquidity provision
```

The same "momentum" idea becomes dozens of near-independent books once separated by asset class, holding period, and desk. **Breadth is manufactured by replication across the cross-product — that is the entire point.**

### 1.2 The math that makes it work — √N of decorrelated books

Two results govern everything.

**(i) The Fundamental Law of Active Management** (Grinold & Kahn): `IR ≈ IC · √Breadth` — information ratio ≈ skill (forecast-to-realized correlation) × √(number of *independent* bets per year). Doubling independent breadth at constant skill raises IR by √2 ([CFI](https://corporatefinanceinstitute.com/resources/career-map/sell-side/capital-markets/fundamental-law-of-active-management/); [AnalystPrep](https://analystprep.com/study-notes/cfa-level-2/state-and-interpret-the-fundamental-law-of-active-portfolio-management-including-its-component-terms-transfer-coefficient-information-coefficient-breadth-and-active-risk-aggressiveness/)). This is *why* platforms replicate a few skills across many instruments/frequencies.

**(ii) The portfolio-of-uncorrelated-books result.** For `N` books each with standalone Sharpe `s`, equal risk weight, equal pairwise correlation `ρ`:

```
S_portfolio = s · √( N / (1 + (N-1)·ρ) )
```

- `ρ = 0` → the clean √N law: 100 independent books at Sharpe 0.5 → portfolio Sharpe **5**.
- `N → ∞` → a hard ceiling of `s / √ρ`. **Correlation, not book count, is the binding constraint** ([ReSolve](https://investresolve.com/portfolio-optimization-case-study-managed-futures/); [TradingWhale](https://tradingwhale.io/low-correlation-portfolio-optimization/)).

Plugging `ρ = 0.1`:

| N books (ρ=0.1) | Sharpe multiplier |
|---|---|
| 50 | ~2.9× |
| 100 | ~3.0× |
| ∞ (ceiling) | 1/√0.1 ≈ **3.16×** |

So even mediocre pods (Sharpe ~0.5–0.8 each) combine into portfolio Sharpe **~2.5–3** at ~50 books and ρ≈0.1 — and you are ~90% of the way to the asymptotic ceiling by N=50. Getting ρ from 0.3 → 0.1 lifts the ceiling from ~1.8× to ~3.2× — **a bigger lever than any single signal.** This is why the desks obsess over decorrelation: *adding a low-ρ mediocre book beats adding a high-Sharpe book that correlates with what you already own.* It independently explains the industry claim that the top-10 multi-strat index has run a Sharpe near 3 (~3× broad HFRX — secondary estimate; [Young & Calculated](https://youngandcalculated.substack.com/p/how-multi-manager-hedge-funds-actually)).

**This is exactly the architecture our harness already encodes.** `IR = IC·√breadth`, breadth from *decorrelated pods (different instruments/drivers), not more equity-selection signals*, with the `pod_orthogonality` gate measuring corr-to-ensemble and the `combined_book.pod_admission` corr gate to the *combined* book. We built the right machine; the question is how many genuinely-decorrelated books we can feed it.

### 1.3 The risk / capital architecture *is* the edge

The desks' returns come from portfolio construction and risk engineering over a diversified set of *ordinary* edges — not proprietary alpha per pod ([Confluence GP, "platform design beats star PMs"](https://www.confluencegp.com/articles-and-news/millennium-s-pod-system-how-platform-design-beats-star-portfolio-managers)). Four stacked, mostly-independent multipliers:

1. **√N of decorrelated books** — the dominant term (§1.2). ~50–100 books at ρ≈0.1 → ~3× standalone Sharpe.
2. **Leverage to a target vol** — because diversification collapsed portfolio vol, the platform re-levers the *diversified whole* back up to its return target. Individual fundamental L/S pods reportedly run ~4–8× gross; platforms run ~5–10× gross, top-10 averaging ~8.5× (Goldman analysis cited in [Young & Calculated](https://youngandcalculated.substack.com/p/how-multi-manager-hedge-funds-actually)). Citadel Wellington reportedly ~5× to turn low-vol alpha into 10–15% fund returns *(secondary characterization)*.
3. **Hard, automatic drawdown stops** — Millennium-style: ~5% drawdown → ~50% capital cut; ~7.5% → pod terminated; de-risking begins ~2.5–3% from peak ([Young & Calculated](https://youngandcalculated.substack.com/p/how-multi-manager-hedge-funds-actually)). This *bounds each pod's tail loss*, which is what makes #2 survivable. Citadel/Point72 negotiate stops individually. *(Exact non-Millennium levels are not public.)*
4. **Execution & financing edge** — prime-brokerage financing, cross-margining, and (for the market-making arm) internalization.

Capital is allocated on rolling risk-adjusted PnL (30/90-day + inception Sharpe, drawdown-from-peak, factor overlap, win rate); Millennium runs ~15–20% annual PM turnover *as a feature* of the stop discipline ([Confluence GP](https://www.confluencegp.com/articles-and-news/millennium-s-pod-system-how-platform-design-beats-star-portfolio-managers)). The **pass-through fee model** (operating costs — comp, data, tech, financing — billed directly to investors, reportedly ~7–8%/yr; ExodusPoint ~8.4% in an 11%-net year — [peakframeworks](https://www.peakframeworks.com/post/who-are-the-major-hedge-fund-pods)) externalizes the arms-race cost onto LPs, letting platforms outbid single-managers for talent/data/infra — the very inputs that produce more decorrelated books.

The **signature output is stability, not headline CAGR**: Millennium ~14%/yr since 1989 with a loss in only one year (2008, −3.5%) and reportedly no monthly loss >1% since 2018; Citadel Wellington ~19.5%/yr since 1990 ([hedgefollow](https://hedgefollow.com/funds/Citadel+Advisors/Performance-History); [CNBC 2024](https://www.cnbc.com/2025/01/02/ken-griffins-flagship-hedge-fund-at-citadel-climbs-15point1percent-in-2024.html)). High Sharpe, tiny drawdowns, positive in almost every regime — that is the √N + stops machinery, not luck.

### 1.4 Market-making / liquidity provision — a distinct, huge, infra-gated family

Not a directional forecast — it earns the bid-ask spread and rebates for providing liquidity, and it is enormous. **Citadel Securities** (the market-maker, legally separate from the fund) reported ~$6.3bn net trading revenue in 2023 and a record ~$9.7bn in 2024, handling ~23% of US cash-equity volume and ~40% of US retail volume ([Bloomberg](https://www.bloomberg.com/news/articles/2024-05-15/citadel-securities-revenue-reaches-2-3-billion-in-first-quarter); [Risk.net](https://www.risk.net/awards/7958404/flow-market-maker-of-the-year-citadel-securities)). The edge is **internalization + scale**, dependent on ultra-low-latency infra, colocation, exchange memberships, PFOF relationships, and inventory capital. **Structurally unreachable for a small EOD operation** — it is an infrastructure business, not a signal. It is one of the crown jewels precisely because it is high-capacity, steady, and decorrelated from directional books.

### 1.5 The two quant quadrants — and which one we belong in

The Fundamental Law admits two ways to a high IR:

| | **Medallion quadrant** | **AQR quadrant** |
|---|---|---|
| Per-signal skill (IC) | Tiny (~50.75% hit rate — [cornell-capital](https://www.cornell-capital.com/blog/2020/02/medallion-fund-the-ultimate-counterexample.html)) | Modest but durable |
| Breadth source | Astronomical — days-to-weeks holds, millions of trades, high leverage | Many factors × many asset classes, low turnover |
| Sharpe | >2.0 (Medallion ~63% gross, Sharpe >2) | Per-premium ~0.4–0.7 |
| Capacity | Hard cap ~$10B (RenTec returns capital; RIEF earns ordinary returns) | Tens of billions |
| Requires | Low-latency infra + execution edge | Public research + patient capital |

RenTech maximizes √Breadth via **speed**; AQR gets breadth from **asset-class span at low turnover**, publishing the datasets (per-factor Sharpes ~value 0.53 / momentum 0.64 / carry 0.57 / defensive 0.68 — [Century of Factor Premia](https://www.aqr.com/Insights/Datasets/Century-of-Factor-Premia-Monthly)). AQR's *Trading Costs* study (on ~$1T of live trades) shows real costs are <1/10th of academic estimates, so factor capacity is "more than an order of magnitude larger" than believed — **but the same framework shows short-term reversal (highest turnover) has the smallest capacity**: turnover, not signal discovery, is the binding constraint ([aqr.com/Trading-Costs](https://www.aqr.com/Insights/Research/Working-Paper/Trading-Costs)). AQR's own work finds factor *timing* predictability "relatively modest" and likely unable to overcome frictions.

**Verdict: we are an AQR-quadrant shop and must stay there.** Modest-IC, capacity-rich, low-turnover premia, diversified across many factors and asset classes, ensembled and implemented carefully with orthogonality gating. Do **not** chase the Medallion quadrant — its Sharpe depends on latency infra and a capacity ceiling that structurally excludes us. Our existing program (QUALITY+VALUE core, trend/carry/rotation pods, pod-orthogonality gating) is already pointed at the right quadrant. This also aligns with the standing strategic caveat: the information-edge arms race is unwinnable (McLean-Pontiff: post-publication factor returns fall ~58%); our leverage is analytical + behavioral/structural breadth, not a faster signal.

---

## Part 2 — The 10x Plan for Dawo's Book

### 2.0 What "10x" honestly means, measured against our reality

**Current honest state.** A 4-pod multistrat (equity ensemble `neutral_ls` in-sample L/S Sharpe **0.57** net-10bps; `carry_curve` **0.293** — best ETF pod; `macro_rotation` **~0.10**, crisis-diversifying corr_to_SPY −0.16; `trend_tsmom` **~0.02**), a VIXM crisis-hedge sleeve sealed as `long_vol_tail_mt:v1` and (per the adversarial-review journal) wired in as a 5th sleeve (combined overlay in-sample **maxDD −11.4%→−8.2%, Sharpe 0.86→0.99**), a deployed high-capacity long-only breadth book `univ_breadth_lo:v1` (~800 names, LO net Sharpe **0.625** but carries market beta), and an options-flow pod (`options_flow:v1`, corr-to-ensemble **0.105–0.277** — first genuinely orthogonal equity-universe signal — sealed on a forward track, **not yet in the multistrat book**). The realistic combined Sharpe is **modest (~1.0 in-sample overlay)**, capacity-limited to under-covered mid-caps ($1–15B; decays 0.76 @$50M → 0.37 @$5B → 0.06 @$25B), single-frequency (monthly EOD), and **single-regime-unproven** — the forward ledger is the sole arbiter and does not resolve until ~2026-10 (90d) / ~2027-07 (365d).

**So a literal 10x (IR from ~0.5–1.0 to ~5–10) is NOT achievable for us** (see §2.5 verdict). "10x" is reframed as the disciplined pursuit of the multipliers in §1.3 that *are* reachable: **more decorrelated books (√N) + vol-target leverage on the diversified whole + hard drawdown stops.** The honest reachable target is a *net, live-confirmed* portfolio Sharpe of **~2–3** — roughly 2–4× today's honest baseline. That is a genuine, defensible improvement built the same way the big desks build theirs; it is not a magic signal, and it is contingent on the forward ledger confirming the in-sample decorrelation survives.

The plan below is staged by **cost/feasibility**, with honest expected-IR contribution and the failure mode for each lever.

---

### Phase 1 — Data-in-hand & free backfills (weeks, ~$0)

*Theme: harvest the √N and risk-engineering multipliers we already own before buying anything.*

**1A. The risk-allocation + leverage layer — do this first; it is the cheapest multiplier.**
The `multistrat_rp` track already exists (PIT-trailing risk-parity + vol-target leverage + crisis/drawdown de-risk, `combined_book.py:325-367`) but the *sealed live book* uses equal-capital 1/N (Goodhart-clean). Formalize the risk layer as the production overlay: (a) **equal-risk-contribution / vol-target** across all admitted books (not equal-capital — our pods have Sharpes from 0.02 to 0.63 and wildly different vols); (b) **pre-committed hard drawdown stops per book** (de-risk at X%, cut at Y%), mechanical not discretionary — the single most portable piece of the desks' edge (§1.3.3), requires zero infra; (c) **capital reallocation by rolling risk-adjusted PnL** on a fixed cadence. Then re-lever the diversified whole toward a target vol — *constrained by retail/small-account financing* (we will not get 8× gross; assume 1.5–2.5× is realistic). **Expected contribution: the highest per-effort lever in Phase 1** — vol-targeting a set of books with heterogeneous vols and re-levering the low-vol diversified aggregate can plausibly add 30–60% to realized IR *without any new signal*. **Failure mode:** leverage caps + financing cost erode the benefit; drawdown stops that are too tight whipsaw in noise. Keep it forward-tracked; do not claim until the ledger shows it.

**1B. Admit the options-flow pod into the multistrat book.** It is the *first* genuinely orthogonal equity-universe signal we have found (corr-to-ensemble 0.105–0.277; edge survives beta removal 1.454→1.449). It is sealed on a forward track already; once the corr-to-combined-book gate is checked on live-ish returns, promote it to a full sleeve. **Expected: a real (if thin) decorrelated book** — underpowered on ~2yr/22–23 anchors, so size it modestly and let the panel accumulate free. **Failure mode:** the mid-cap subset is weak (0.098); the alpha may concentrate in liquid large-caps where capacity is fine but our edge is thinnest.

**1C. Powered insider Form-4 retest — the #1 false-null.** Genuine diversifier (corr-to-ensemble −0.359) + a robust published anomaly (Cohen-Malloy-Pomorski), rejected only on an underpowered 89-name/2023+ partial crawl. The deep+wide 2003+/full-universe crawl is already running detached (`scripts/backfill_insider_form4.py --skip-covered`, 491 names since 2008). Re-run the `pod_orthogonality` seat test at full power. **Expected: a plausible new decorrelated seat** — this is the best-odds new *equity-universe* book we have. **Failure mode:** the incremental-IC CI straddled 0 at low power; it may still not clear the 6-seat MDE.

**1D. Per-market / directional cross-asset reformulations (the demean lesson).** The dollar-neutral cross-sectional *demean* strips directional alpha — confirmed 4× (carry v1 0.29 → v2 demeaned 0.128; value −0.33 → per-market timing −0.05; COT sign-flip → per-market timing +0.067). Rebuild `value_gtaa` (total-return series + raw cross-sectional rank + per-market net-exposure timing + pre-2008 history) and the **disaggregated managed-money COT-index percentile + per-market timing** book (the COT axis is genuinely orthogonal, corr_to_SPY ≈ 0 in every cut; data already backfilled — 186k rows 2013–2026). **Expected: modest** — these recover alpha only where an underlying edge exists (value's is regime-dependent; COT's momentum was non-stationary). Cheap to test; low prior. **Failure mode:** the axes were rejected on *edge*, not orthogonality — reformulation may not resurrect a signal that was genuinely weak.

**1E. EPS estimate-revision seat (with strict PIT guards).** The one thread both the equity sweep and the real-economy within-sector work converged on, and *distinct* from the redundant rating_drift (which added +0.635 to the ensemble). Needs dated estimate vintages (as-of snapshots). **Critical: FMP restates estimates — backtesting revisions on FMP silently invites look-ahead bias.** Guard hard against vintage bias; this is exactly where I/B/E/S earns its five-figure cost, which we will not pay. **Expected: low-moderate, ensemble-improvement not diversifier** — revision momentum overlaps price-momentum and rating-drift. Treat as a candidate 6th ensemble seat, gated by the MDE test.

> **1E STATUS (verified 2026-07-27) — not "dead", *forward-accumulating*.** FMP was checked directly: the `historical-analyst-estimates` / `analyst-estimates-historical` / `estimates-historical` endpoints all **404 (do not exist)**; the working `stable/analyst-estimates` returns only *current* consensus per fiscal period (our tier caps it at limit=10, annual-only). So **pre-2026 vintages are permanently unbackfillable from FMP** — historical contemporaneous values are overwritten, and only a dated-vintage archive (I/B/E/S/Refinitiv, five-figures) has them. BUT our own `consensus_estimates` table has silently become a **PIT vintage panel**: it keeps every fetch (`fetched_at`), with **103 snapshot dates since 2026-03-23 and 15–76 vintages per (symbol, period)**. So the path is FORWARD: build the revision-momentum signal off `consensus_estimates` vintages and let it mature (~12–18 mo of revision cycles), $0. Retest ~2027. (US-only — the table has no non-`us` rows.)

**1F. Universe-breadth √N is already deployed — keep compounding it.** `univ_breadth_lo:v1` (LO net 0.625) and the MN L/S N2000 (0.44) turn the *same* validated signals loose on ~1,000+ held names instead of 89 — a pure √N/robustness lever at zero new-data cost. Continue running the ensemble at breadth; this is the cheapest capacity we have (caveat: LO carries market beta; the MN variant is the cleaner alpha book).

**1G. COUNTRY / REGIONAL-EQUITY ROTATION pod — the cheapest genuinely-new orthogonal axis (added 2026-07-27).** International was previously scoped as "capacity, not orthogonality, and needs expensive PIT fundamentals" — **true only for single-stock international factor investing** (global value/quality/momentum are correlated across regions; PIT intl fundamentals are five-figures and we have none — `consensus_estimates` is US-only). But international at the **INSTRUMENT level** is genuinely orthogonal and *free*, and it fits the plan's core lesson exactly: *new decorrelated books come from new instruments, not new equity signals.* A cross-country rotation book on liquid US-listed country/region ETFs (momentum + value + curve/FX-carry timing, **per-market/directional — the demean lesson**) is driven by country macro + currency, a DIFFERENT axis from our US-*sector* `macro_rotation` pod. **Data status: mostly in-hand or free.** EFA (developed-ex-US, 2001+) and EEM (emerging, 2003+) are already deep in `market_price_daily`; the single-country set (EWJ/EWG/EWU/EWC/EWA/EWZ/EWY/EWT/EWH/INDA/MCHI/FXI/EWW/… ~20 covered) is present but shallow (2024-09+) and **free to backfill deep via yfinance** — the exact pattern used for the futures (2A) and VIX pods. FX is already partially covered by the futures pod (@6E/@6J/@6B + global commodities); a dedicated G10 FX-carry sleeve would add rate-differential data (mostly free via FRED). **Expected: a real crisis-diversifying, low-US-equity-correlation book** — the country-rotation/GTAA family is a canonical AQR-quadrant sleeve. **Failure mode:** country ETFs carry global-equity beta (net-exposure timing must earn its keep, or it just re-bets the market — the corr-to-combined-book gate will catch it); single-country liquidity/expense drag; broad-index rotation (EFA/EEM/SPY) is coarse. **Cheapest new-orthogonality build on the board now that the free equity axes are exhausted.**

> **Phase 1 honest expected outcome:** combined *in-sample/forward-tracked* Sharpe drifts from ~1.0 toward **~1.3–1.5**, dominated by 1A (risk/leverage engineering) and 1B/1C (two plausibly-new decorrelated books). Most of the equity-universe axes are near-exhausted; do not expect a new 0.5-Sharpe standalone signal here.

---

### Phase 2 — Cheap data buys that unlock genuinely new axes (~$1–2k/yr total)

*Theme: the E-search proved the equity/price/macro axes on our grid are exhausted with data-in-hand. New decorrelated books now require new **instruments** — and two are shockingly cheap.*

**2A. Native futures term-structure — buy first (~$270/yr, Norgate).** This is the **highest orthogonality-per-dollar item in the entire plan.** ~100 liquid contracts across commodities, rates, FX, metals, energy, with both continuous and individual contracts so we compute our own roll/carry (history to ~1980). It directly fixes the instrument-diversity gap our ETF carry pods hit — recall carry v1→v2 collapsed 0.29→0.128 under dollar-neutral demeaning on *ETF* proxies; native futures carry/curve on real contracts, built **per-market/directional** (the demean lesson), avoids that. Unlocks the canonical managed-futures / commodity-carry / FX-carry / rates-curve-roll books — the crisis-diversifying, low-equity-correlation family the big desks lean on. **Expected: the single most promising new-book unlock** — genuinely different return drivers, capacity-rich, low turnover, squarely AQR-quadrant. **Failure mode:** our existing `trend_tsmom` already runs TSMOM on broad ETFs — the *new* alpha is in carry/curve and in the instrument breadth, not in re-running trend; guard against re-betting the existing trend sleeve (the corr gate will catch it).

**2B. Options IV / skew / surface — buy second (~$599 one-time + $99/mo, ORATS near-EOD).** The only cheap route to a real IV/skew/greeks surface (2007-present, survivorship-free). Confirms our standing priors: Databento OPRA (~$600/GB, ~$61k full catalog) stays **rejected**; Polygon flat-files (already ingested, OHLCV only, no IV) are fine for the put/call flow pod but are not a surface source. ORATS unlocks a genuinely new driver family — **skew / gamma / dispersion / variance-risk-premium** — decorrelated from L/S, trend, and carry. Note the prior finding that *ETF-level* VRP was dead (short-vol is +0.587 equity beta, −92% volmageddon tail); the live axis is **contract-level cross-sectional skew/dispersion**, not index short-vol. **Expected: a plausibly-new decorrelated axis** if the cross-sectional skew signal survives net-of-cost. **Failure mode:** options are cost-fragile at EOD; dispersion needs many contracts; the BS IV re-solver was already ruled a "tar pit" (American exercise, stale EOD price, missing borrow) — ORATS's pre-computed surface is the whole reason to pay.

**2C. Merger-arb / event-driven from free EDGAR (~$0, build cost only).** Deal terms are fully reconstructable from SEC EDGAR (DEFM14A / S-4 / 8-K, full-text 2001+). Merger-arb spread capture is a deal-completion insurance premium — idiosyncratic to regulatory/deal outcomes, **highly orthogonal** to beta/trend/carry/vol, *except a known left-tail spike in risk-off crashes* (spreads blow out when deals break in a selloff). **Expected: a genuinely new, capacity-modest family** — build a deal parser + spread tracker, forward-track it. **Failure mode:** the crash-tail correlation means it is *not* a clean crisis hedge; size for the deal-break tail. Meaningful build effort (parser + PIT deal database).

**2D. Borrow-carry corr-check (~$350–950/yr, ORTEX) — cheap, low priority.** Free FINRA short interest + SEC FTD give positioning but are bi-monthly/lagged (too coarse for fast squeeze timing). ORTEX adds cost-to-borrow / utilization. Borrow-fee/HTB carry is genuinely orthogonal; squeeze/crowdedness is momentum-adjacent (may overlap our L/S short book). **Expected: low** — run it as a corr-check, not a headline book. **Failure mode:** the orthogonal part (borrow carry) is small-capacity; the large-capacity part (crowding) overlaps momentum.

> **Phase 2 honest expected outcome:** if **2–3 of these four prove out net-of-cost and clear the corr-to-combined-book gate**, combined forward-tracked Sharpe reaches **~1.5–2.0**. Futures (2A) is the anchor bet; options-skew (2B) and merger-arb (2C) are the genuine new families. This is where the real decorrelation breadth comes from — new *instruments*, not new equity signals.

---

### Phase 3 — Infra/data-gated levers (defer; document the ceiling)

*Theme: everything here needs institutional data, latency infra, or budget we do not have. Named so the ceiling is explicit, not to build now.*

- **Intraday / tick (reversal, stat-arb, market-making).** Polygon/Databento/Algoseek feeds are affordable ($199–4k) but full US trades+quotes is multi-TB/yr and MBO tens of TB — *storage/compute costs more than the feed*, and the alpha is fast-decaying + cost-fragile (our own overnight pod died at 1.49 bps/trade breakeven). Fights the EOD/no-latency posture. **Market-making proper is structurally unreachable** (§1.4). **Defer indefinitely.**
- **Global PIT fundamentals (global factor breadth).** Prices are cheap; clean point-in-time international fundamentals start at low-five-figures/yr (FactSet/LSEG/Capital IQ, quote-only). This buys *capacity/robustness* (same factors, more names) — **not a new axis**. Defer unless AUM justifies it.
- **Fundamental alt-data (card/satellite/web).** Genuine demand axis but priced out — HFs average ~$1.6M/yr / ~$80k/dataset; transaction panels the priciest tier. Crowded, earnings-concentrated. **Priced out; defer.**
- **I/B/E/S / OptionMetrics IvyDB gold-standard feeds.** Five-figures+/yr, realistically only via WRDS/academic affiliation. Extend FMP with PIT guards (1E) instead.

---

## Part 3 — Data-Requirements Matrix (ranked)

Ranked by **alpha potential × orthogonality × (1/cost) × feasibility** for a small EOD shop. Orthogonality is vs our equity L/S + trend + carry + vol pods.

| Rank | Data class | Status | Vendor / source | Approx cost | Orthogonality | Unlocks | Verdict |
|---|---|---|---|---|---|---|---|
| **1** | Futures term-structure / continuous | **buy** | Norgate Data | **~$270/yr** | **High** | managed-futures, commodity/FX carry, rates curve-roll | **Buy first** — highest orthogonality/$; fixes ETF-proxy demean gap |
| **2** | Options IV / skew / surface | **buy** | ORATS near-EOD | **~$599 once + $99/mo** | **High** | skew, gamma, dispersion, VRP | Buy second — only cheap real-IV surface; new driver family |
| **3** | Deals / M&A / event | **have (free)** | SEC EDGAR + own parser | **$0** (build cost) | **High** (crash-tail caveat) | merger-arb, event-driven | Build — genuine new family, free data |
| **4** | Insider Form-4 | **have (free, crawling)** | SEC EDGAR | **$0** | High (corr −0.359) | insider-conviction equity seat | Powered retest (Phase 1C) — #1 false-null |
| **5** | Options put/call flow | **have (ingested)** | Polygon Options Starter flat-files | **$0 incremental** | Mod-High (0.105–0.277 to ensemble) | positioning-flow equity seat | Admit to book (Phase 1B); thin panel, accumulate free |
| **6** | Free macro (regime + positioning) | **have (free)** | FRED/ALFRED, CFTC COT, Treasury, EIA | **$0** | High as *conditioners* | macro-regime tilt, COT positioning | Keep — conditioner not standalone trend; already backfilled |
| **7** | Short interest / FTD / borrow | **partial** | FINRA + SEC FTD free; ORTEX borrow | **$0** / ~$350–950/yr | Moderate | borrow-carry, crowding | Corr-check only (Phase 2D); coarse timing |
| **8** | Estimate revisions | **have (FMP)** | FMP (I/B/E/S = gold std, gated) | FMP cheap | Low-Mod (overlaps momentum) | revision-momentum ensemble seat | Extend FMP w/ **strict PIT guards** (Phase 1E) — vintage-bias trap |
| **9a** | Country/region-equity ETFs (instruments) | **have + free backfill** | in `market_price_daily` (EFA 2001+, EEM 2003+); rest via yfinance | **$0** | **High** (country macro + FX ≠ US sector) | **country-rotation / GTAA pod (1G)** | **Build — cheapest new orthogonal axis** |
| **9b** | Global single-stock + intl PIT fundamentals | **partial** | prices cheap; PIT fundamentals institutional | 5-fig+/yr | Low (breadth, not new axis) | global factor breadth | Defer — capacity, not decorrelation (US-only consensus today) |
| **10** | Intraday / tick equity | **not needed** | Polygon/Databento/Algoseek | $199–4k + storage | Mod-High but cost-fragile | reversal, stat-arb, intraday | Defer — fights EOD posture; storage > feed |
| **11** | Fundamental alt-data (card/sat/web) | **priced out** | Consumer Edge / Yipit / Thinknum / Orbital | $50k–$1M+/yr | Mod-High | demand nowcasting | Defer — priced out, crowded |
| **—** | Options OPRA full history | **REJECTED** | Databento OPRA | ~$600/GB (~$61k full) | n/a | (raw quotes, no IV) | Rejected (standing decision); ORATS is the cheap path to IV |

**Standing decisions confirmed:** Databento OPRA rejected on cost; Polygon options flat-files (2yr, 496 days / 7,724 underlyings / 2.15M rows) ingested and archive-forward job wired; CFTC COT (250k rows 2000–2026 + 186k disaggregated managed-money) and insider Form-4 and news (139k articles 2017+) backfilled free; VIXM/VXZ (2011+/2018+) backfilled free via yfinance.

---

## Part 4 — Honest Verdict: the achievable ceiling & Dawo's real edge

**A literal 10x — portfolio IR of 5–10 — is not achievable for a small, EOD, no-execution-infra operation, and no plan here pretends otherwise.** The desks' order-of-magnitude comes from the *product* of four multipliers — √N of ~50–100 decorrelated books (funded by pass-through fees and 300+ human teams), ~5–10× gross leverage on prime-broker financing, hard automatic drawdown stops enforced by dedicated real-time risk systems, and an execution/market-making edge — and we can only reach the *first partially* (a realistic ~15–25 genuinely-decorrelated books, gated hard on orthogonality, once Phase 2's futures/options/merger-arb families are added to the ~5 we run), the *third fully* (mechanical vol-targeting + drawdown stops cost nothing and are the most portable piece of the edge), the *second in a constrained form* (retail financing caps us near ~1.5–2.5× gross, not 8×), and the fourth **not at all**. Stacking what is reachable, the honest ceiling is a **net, forward-ledger-confirmed portfolio Sharpe of ~2–3** — a genuine 2–4× over today's modest ~1.0 in-sample baseline, capacity-bound to under-covered mid-caps ($1–5B), still single-regime-unproven until anchors mature (2026-10 / 2027-07), and contingent on the in-sample decorrelation surviving live. That is a real, defensible improvement built exactly the way the professionals build theirs (decorrelation + risk engineering, not a magic signal) — but it is not Millennium, and claiming otherwise would fail our own falsify-not-optimize discipline. **Dawo's actual comparative advantage is not out-Sharpe-ing the platforms** — it is the two things a real fund structurally cannot show a client: a **verifiable, leak-proof forward-ledger calibration record** (sealed, SHA-256-committed, arbiter-of-record) and **reasoning-at-breadth** — selling *calibrated reasoning and an auditable track record* rather than raw performance, in the AQR quadrant, while the fund book compounds quietly as proof-of-skill rather than as the product itself.

---

## Execution log (2026-07-27)

**1A EXECUTED — risk-allocation lift FALSIFIED (the falsify-not-optimize check bit).** Ran `combined_book.analyze`
on the live book (SPY-proxy equity leg + the 4 deterministic diversifier pods: rotation/trend/carry/VIXM-tail),
150 monthly anchors:
- **Decorrelation is ALREADY excellent**: decorr ratio **0.39** (combined vol = 39% of weighted-avg pod vol);
  pairwise ρ mostly <0.4; every diversifier NEGATIVELY correlated to equity (tail −0.57, rotation −0.22, carry
  −0.19, trend −0.13). The pods are genuinely orthogonal — the √N benefit is real and captured by equal-capital.
- **Inverse-vol risk-parity does NOT beat equal-capital**: Sharpe 0.142 < 0.169 (per-month; ~0.585 vs 0.49
  annualized). Inverse-vol down-weights the high-Sharpe equity leg → hurts. Equal-capital 1/N is already
  near-optimal AND Goodhart-clean. (Caveat: the SPY equity proxy overstates equity vol; the true market-neutral
  book is lower-vol, so the sign could shift — but the finding that re-weighting is not a free lift stands.)
- **Vol-target leverage is Sharpe-NEUTRAL**: the diversified book's vol is so low (~4.4% ann) that hitting a 10%
  target implies **~7.8× leverage** — unreachable at retail (~2× cap), and leverage scales RETURN not IR.
- **CORRECTION to §1A/§2.5:** the "ERC/vol-target adds 30–60% IR" claim was OVERSTATED. On our pods, the
  risk-RE-WEIGHTING lever is largely spent (1/N is near-optimal). The reachable IR gain is **adding more
  decorrelated books** (Phase 1C insider, Phase 2 futures/options/merger-arb), exactly as the √N math implies —
  NOT re-weighting the existing 5. Leverage remains a return-scaler (retail-capped), not a Sharpe lever.

**Net-effect on the plan:** the honest ceiling (§2.5, ~2–3 net Sharpe) still holds, but its SOURCE is corrected —
it comes entirely from decorrelated-book count (√N) + the new-instrument families in Phase 2, with equal-capital
allocation + modest (~2×) leverage. The risk-engineering multiplier the report leaned on is smaller than assumed.

**1C EXECUTED — insider powered to a NULL (not the #1 false-null the report hoped).** The durable `--skip-covered`
crawl deepened to 66+ names pre-2010 (180 names / 113k rows, 2008+). The powered quarterly test (76 anchors,
2008-2026, 90d) = mean IC 0.0006, Sharpe −0.06 (~zero), SIGN-FLIPS across halves (H1 +0.255 → H2 −0.391),
corr_to_SPY −0.086. NOT a false-null — a genuine NON-STATIONARY null (post-2017 decay/reversal of the
Cohen-Malloy-Pomorski anomaly). NOT admittable. (Of the review's 3 flagged false-nulls: universe-breadth +
tail-hedge flipped to real wins; insider is a genuine null on powering.)

**1E EXECUTED — dead.** `estimate_revisions` = 148 rows / 2026-only (13 ingest dates), no history. Not
backtestable without a deep dated FMP vintage backfill (the vintage-bias trap). Skipped.

**2A EXECUTED — futures unlocked for FREE (not $270/yr) and it's a 16× UPGRADE to the trend sleeve.** yfinance
carries deep (2005+) front-month continuous futures for all asset classes → the Norgate spend is unnecessary for
the trend family. Backfilled 14 contracts (`scripts/backfill_futures.py`); built `futures_pod.py`
(`futures_tsmom:v1`, sealed @2026-06-30). RESULT (245 months): Sharpe **0.332**, corr_to_SPY **−0.02** (orthogonal
crisis-diversifier) — but corr **0.62** to the existing ETF `trend_tsmom` (~0.02 Sharpe). So NOT a new decorrelated
book (report's warning holds), but real contracts give **16× the ETF trend pod's Sharpe on the same family** →
REPLACE `trend_tsmom` with the futures version at the next fresh cadence anchor. Futures CARRY (the genuinely-NEW
family) still needs the historical term structure — Norgate ($270/yr) or Databento — since yfinance front-month
continuous can't express curve-roll.

### Discipline carried through every recommendation
Backtest to **falsify, not optimize** (walk-forward, anchor-block bootstrap + MDE, per-regime, net-of-cost, no Goodhart). **PIT everywhere** (the FMP estimate-vintage trap is the sharpest edge of this). The **forward ledger is the sole performance arbiter** — nothing above is a claim until anchors mature. Build cross-asset pods **per-market/directional**, never dollar-neutral-demean (confirmed 4×). **Never place a trade or move money** — construction + tracking only; a human executes. No `fly deploy` from this track.
