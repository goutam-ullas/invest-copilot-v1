# New Datasets & Alpha Levers — Research v1 (2026-07-26)

## The correction I owe

The EXTENSION-5 sweep concluded "the pod frontier is closed." That was **too strong** — it was true only for one
slice: **price / macro / technical axes, on the ~89-name easy_games grid, at monthly frequency.** Probing the DB
for what data we actually hold overturns the broad claim. Two whole categories were untouched: **universe breadth**
and **already-ingested alt-data.** The user's push was correct — there is more.

## First, honestly reframe "hundreds of pods"

Citadel/Millennium run "hundreds of pods" but that is NOT hundreds of undiscovered signals. It is ~7 alpha
FAMILIES — value, momentum/trend, carry, mean-reversion, event/merger, relative-value, market-making — replicated
across **hundreds of instruments × multiple frequencies × many teams**, plus heavy **liquidity provision /
market-making** (a huge, distinct alpha that needs speed + execution infra). Our pod count is small for three
concrete, fixable reasons, none of them "we ran out of ideas":
1. **One tiny universe** — 89 mid-caps, when we hold prices for **10,056 US names** (21,922 in Sharadar).
2. **One frequency** — monthly EOD. No intraday (overnight already showed EOD-cost kills the fast stuff).
3. **One data class exploited** — price + fundamentals + FRED. We have **news, positioning, flows, supply-chain,
   revisions** sitting in the DB, unmodelled.

So the reachable expansion is **more instruments + more of our own alt-data**, not intraday/market-making (which
need infra we don't have). Below, grounded in a 2026-07-26 read-only DB probe.

## Tier 1 — untapped, data IN HAND or free (build these)

### 1. UNIVERSE BREADTH — the single biggest lever, ZERO new data
IR = IC·√breadth. We run the ensemble on **89** names; we have prices for **10,056** and fundamentals for
**17,801**. The DETERMINISTIC core (value/quality/momentum + the deterministic seats) scales to thousands
trivially — only the LLM seats (forward-analytical/uncertainty) are cost-bound. Going 89 → ~1,500 liquid names is
**√(1500/89) ≈ 4×** the breadth if IC holds. The honest tension (already half-known from the deep-backbone work):
mid-cap alpha is higher but low-capacity; large-cap IC is lower but √N compensates and capacity rises. **Deliverable:
run the deterministic ensemble on a 1,000-3,000-name liquid universe, measure IC-vs-N and the net-of-capacity
Sharpe.** This is the closest thing we have to "add 50 pods" — breadth via names, exactly how the big funds do it.

### 2. NEWS / EVENT pod — real, deep, symbol-linked data already ingested
`news_articles_raw` = 139,306 articles (≈4-60k/yr, **2017→2026**); `news_event_symbol_link` = **48,978 links
across 358 names**; `news_events` = 10,952 LLM-classified events (event_type, severity, horizon_impact_days). A
genuinely DIFFERENT INPUT (text/event, not price/fundamentals). Cross-sectional signal = news-flow sentiment /
event-severity / abnormal-news-volume per name. Backtestable NOW (2017+, 358 names — a decent cross-section), no
backfill. Caveat: it's an equity signal (measure corr-to-ensemble) and news decays fast (test short horizons +
net-of-cost). But it's the biggest in-hand alt-data surprise.

### 3. CFTC COT — futures-positioning pod (free, deep-backfillable)
`macro_cftc_cot` holds the Commitments of Traders across **87 markets** — equity-index (S&P/Russell/Nikkei/MSCI
EM+EAFE), FX (BRL, EUR/JPY…), rates (SOFR), commodities (BBG), crypto (BTC) — with trader-type positioning
(commercial / non-commercial / managed-money) + open interest. Currently ONE snapshot (2026-06-23) but the CFTC
publishes it **free, weekly, back to 1986** → a bounded backfill like the insider crawl. Signal = extreme-
positioning / positioning-momentum per market (the futures analog of our options-flow pod, but across every asset
class). Genuinely orthogonal (a positioning axis, not price/fundamentals). **Highest value-for-cost new pod.**

## Tier 2 — cheap backfills of already-scaffolded data

### 4. Estimate-revision pod (EPS-revision momentum)
`estimate_revisions` exists (thin: 55 names, no depth). EPS-revision momentum is a TOP-tier documented equity
anomaly and is DISTINCT from our rejected `rating_drift` (which was rating-mix changes, not EPS-estimate changes).
Backfillable from FMP historical estimates. Equity → measure corr-to-ensemble (it may be the one equity signal
that isn't redundant, since revisions lead prices). Worth a proper test; the plan's earlier "skip estimate_revisions
(dating)" caveat is about PIT hygiene, solvable with the `revision_date` column now present.

### 5. Supply-chain momentum spillover
`supply_chain_edges` (customer/supplier links, 27 names, thin) → the Cohen-Frazzini "Economic Links and
Predictable Returns" anomaly: a firm's return predicts its customers'/suppliers' returns next month (attention
under-reaction across the graph). Extractable from the 10-K text we ALREADY hold (`company_docs`) via LLM at
bounded cost. Genuinely orthogonal (a network signal). Gated LLM spend to backfill the edge graph.

## Tier 3 — paid / infra (the true institutional frontier)

| Lever | Unlocks | Cost / barrier |
|---|---|---|
| Options IV (Databento/ORATS) | skew, gamma, dispersion, proper VRP | $ (the standing decision) |
| Transaction / credit-card / satellite / web-traffic alt-data | fundamental NOWCAST (revenue before it's reported) — where modern equity alpha lives | $$$ ($50-500k/yr feeds; needs scale to justify) |
| Global equities + futures term-structure (CME/ICE) | new universes; commodity roll-yield, calendar spreads, global macro | $$ + infra |
| Intraday / tick | stat-arb, short-term reversal, market-making | infra + speed we don't have; EOD-cost already kills the fast axis (overnight pod) |
| Index reconstitution / rebalance flows | predictable S&P/Russell add-delete demand | index-membership-change data (cheap-ish); `etf_constituents` is a partial scaffold |

## Recommended sequence (cheapest-real-lever-first)
1. **Universe breadth** — zero new data, biggest lever, quantifies immediately. Run the deterministic ensemble on
   1,000-3,000 names; report IC-vs-N + net-of-capacity Sharpe.
2. **CFTC COT positioning pod** — free backfill, highest orthogonality-for-cost, all-asset-class.
3. **News/event pod** — in-hand, deep, different input; measure corr-to-ensemble + short-horizon net-of-cost.
4. **Estimate-revision + supply-chain** — cheap backfills; the two remaining equity signals with a real shot at
   not being redundant.
5. Tier 3 = explicit data-cost decisions, only if 1-4 justify the scale.

## Discipline (unchanged)
Every pod gated by `pod_orthogonality` corr-to-ensemble + `pod_admission`. Backtest to FALSIFY (walk-forward,
anchor-block CI + MDE, per-regime, net-of-cost). PIT everywhere. Additive + env-gated; no `fly deploy`; NEVER
trades or moves money; the forward ledger is the sole performance arbiter.

## Honest bottom line
"Frontier closed" was wrong as stated. The PRICE/MACRO/TECHNICAL axes on the 89-name grid are exhausted — but
**universe breadth (free) and several already-ingested alt-datasets (news, COT, revisions, supply-chain) are
genuinely open**, and the true institutional frontier (options IV, transaction/satellite alt-data, global/futures,
intraday) is real but paid/infra-gated. The build-more-pods lever is NOT spent — it just moves from "new price
signals" (spent) to "new instruments, bigger universe, and our own alt-data" (open).
