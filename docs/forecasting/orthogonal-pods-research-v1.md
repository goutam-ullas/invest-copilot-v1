# Orthogonal Strategy Pods — Research & Build Plan v1 (2026-07-24)

**The thesis:** elite multi-strat performance is `IR = IC·√breadth` — many *decorrelated* books + leverage +
tight risk allocation, not a better single sleeve. Our equity-factor ensemble is one modest, capacity-limited
sleeve at its signal-breadth ceiling; the fund suite's long-only variants are ~0.95 correlated (only the
market-neutral pod diversifies). The only way to raise combined IR is to add **genuinely orthogonal STRATEGY
TYPES**, each its own PIT signal + sealed forward ledger. This memo grounds *which* pods are actually buildable
today, corrects a wrong premise, and gives a concrete sequence.

## The pod harness already exists (the key leverage)

A "pod" in our architecture is just: **a PIT signal `{symbol: score}` → `book_construction.book_weights` →
persist under a `book_type` label in `paper_book_positions` → write-once sealed + forward-ledgered → aggregated by
`combined_book`.** Everything after the signal is built and reused (caps, turnover, capacity, seals, inverse-vol
pod aggregation, vol-target leverage, monthly cadence). **So adding a pod = write one PIT scorer + register it.**
That is the whole point of the fund/pod refactor — the marginal cost of a new orthogonal pod is the *signal*, not
the plumbing.

## Corrected reality — the options premise is INVERTED

The standing note said *"options-flow/vol is the cheapest next (Polygon data already ingested; scoring engine is
the gap)."* **This is backwards.** Codebase audit:
- The options **scoring engines already exist and are wired** (`options_flow_sentiment.py`, `dealer_gamma.py`,
  `iv_surface.py`, `expectations/options_implied.py`).
- There is **ZERO persisted, dated options data.** Every options consumer fetches Polygon's `/v3/snapshot/options`
  **live, "now-only", and discards it** (only a derived symbol-level `options_flow_sentiment_scores` table
  exists). Polygon historical option aggregates (`/v2/aggs/ticker/O:…`) are **not wired**. So **an options/IV
  signal cannot be backtested** — there is no history to test against — and the *data layer* is the real gap.

→ **Options-flow is NOT the cheapest next pod.** It is forward-only and needs a new ingester. The genuinely
cheapest *backtestable* orthogonal pods are **event-driven** and **macro/sector-rotation**, whose PIT data exists.

## Pod 1 — EVENT-DRIVEN (PEAD / revision-drift) — RECOMMENDED FIRST

**Why orthogonal:** post-earnings-announcement drift and analyst-revision drift are *underreaction* signals —
a distinct inefficiency from value/quality/momentum, and empirically incremental to them. Decayed but alive:
recent work shows ML + older-surprise conditioning roughly doubles the Sharpe and keeps alphas significant, with
drift persisting where attention is limited (behavioral + limits-to-arbitrage). Transaction costs reduce, don't
eliminate. Our under-covered mid-cap universe is exactly where drift persists (large-cap surprises are arbitraged
fast).

**Data — EXISTS + PIT + backtestable (the cheapest real pod):**
- `earnings_actuals` (`surprise_pct`, `surprise_dir`, PIT `reported_at`, `UNIQUE(symbol, period_end)`) →
  SUE/standardized-surprise → 60–90d drift. Backtestable against `market_price_daily`.
- `consensus_engine.compute_beat_streak` / `compute_rating_momentum`; `sell_side_ratings` + the **deep
  `backfill_rating_history` (FMP grades-historical, ~80 monthly points/name)** → rating-revision-drift, also
  backtestable.
- `event_study.py` / `reaction_priors` (PEAD reaction magnitudes, priced-in vs muted) — reusable, but flag-off
  (`EVENT_STUDY_ENABLED=0`) and only a 1-day reaction today.
- **Gap:** `estimate_revisions` has no historical vintage (forward-only, thin — confirmed); event_study is 1-day,
  not multi-day drift. The build is a *cross-sectional multi-day drift ranker* from `earnings_actuals` +
  `sell_side_ratings` — new scorer, existing data.

**Build:** `evals/event_pod.py` — PIT `event_score(conn, sym, anchor)` = standardized-earnings-surprise (SUE) ×
recency decay + rating-revision momentum, holding ~60d; backtest orth-to-{QV, momentum, ensemble} on the
Sharadar grid; forward-ledger as `book_type="event_pead"`. Cheapest genuinely-new orthogonal seat.

## Pod 2 — MACRO / SECTOR ROTATION — the real diversifier

**Why orthogonal (the strongest case):** cross-asset time-series momentum / macro momentum / carry deliver
returns with *little* exposure to standard equity factors and are **negatively correlated to equities in extreme
markets — a genuine crisis hedge.** A cross-sector or (better) cross-asset rotation sleeve is the pod that
actually decorrelates the single-name book, unlike the redundant long-only funds.

**Data — largely EXISTS (cheapest to PROTOTYPE, backtestable now for the sector version):**
- `macro_factor_tilt` (productionized Layer A, PIT, `as_of` recompute); `two_sleeve_engine._cross_sector_series`
  (sector L/S by macro-tilt, crisis-guarded) — **eval-only, not productionized** → the build is to promote it.
- `macro_regime_outcomes` (regime×{sector,region,factor}×horizon base rates); sector ETFs backfilled to 1998
  (XLK…XLC); deep `macro_panel` (credit spreads BAML HY/IG OAS, VIX, DXY, WTI/copper, COT positioning, NY-Fed
  recession prob); `macro_regime.classify_regime` + the credit-crisis guard (`regime_qv_engine._regime_state`).
- **Gap for the *best* version:** no cross-asset (bonds/commodities/gold) tradable return sleeves, no carry/trend
  engine, no regional-rotation allocator. Gold series was removed. The full cross-asset TSMOM crisis-hedge needs
  new futures/return data; the **sector-rotation version is buildable + backtestable today.**

**Build (two tiers):** (a) NOW — `evals/rotation_pod.py`: promote `_cross_sector_series` to a PIT sector-rotation
score (Layer-A tilt + sector momentum, credit-crisis-guarded), backtest + forward-ledger as
`book_type="macro_rotation"`. (b) LATER — a true cross-asset TSMOM/carry sleeve (bonds/commodities via new
futures data) = the real crisis-hedge diversifier; needs data ingestion + is a bigger build.

## Pod 3 — OPTIONS-FLOW / VOL — forward-only, needs data infra (defer, or start archiving now)

**Why orthogonal:** IV skew / call-put IV spread / the option-to-stock volume ratio / put-call are documented to
predict cross-sectional stock returns *incrementally to size/BM/momentum* (informed traders prefer options for
leverage; skew's residual reflects short-term information flow). Genuinely orthogonal to our equity-factor book.

**Data — the gap is the DATA, not the scorer:** no dated options history exists; the snapshot is now-only.
Two paths, both real work: (a) **start archiving** the live `get_options_snapshot` (IV/greeks/OI/volume) into a
new dated table *now* → a forward-only pod that accrues history (fits the forward-ledger discipline, but can't be
backtested); (b) **buy/wire Polygon historical option aggregates** (`/v2/aggs/ticker/O:…`, paid tier) → some
backtestable history. Realized-vol (`lowvol`) + VIX regime are already PIT and partly in the Defensive fund; the
*new* content options add is IMPLIED vol / order flow, which needs the ingester. **Defer until a pod-1/2 win
justifies the data build — or cheaply stand up the archiver now so history accrues while pods 1–2 mature.**

## Risk aggregation — leverage-to-vol + per-pod limits (extend `combined_book`)

Once ≥2 genuinely-orthogonal pods exist, the √breadth benefit becomes real (unlike the ~0.95-correlated funds).
Extend `combined_book`: keep equal-capital as the sealed default (Goodhart-clean), report inverse-vol
illustratively, **lever the combined market-neutral component to a target vol** (Sharpe-invariant — scales
return), and add **per-pod risk limits + a drawdown-cut rule** (the Millennium/Citadel model: allocate risk
across pods, cut a losing pod fast). Each pod stays its own sealed forward-ledger track so the aggregation is
scored, never assumed.

## Honest reality (do not oversell)

This is a **multi-year, capital- and infra-heavy** path, and the alpha is modest, capacity-limited, and
unproven-live. The decorrelation math only pays if the new pods are *genuinely* orthogonal *and* survive their
own forward ledgers — the whole point of building each as a sealed track, not a claim. **Strategic caveat
(standing):** Dawo's comparative advantage is fundamental reasoning at breadth + verifiable calibration, arguably
better monetized via the reasoning/calibration products (C1/D1/D3) than a capital-intensive multi-strat. The
pod program is the *optionality* the forward ledger must validate before it earns real capital.

## Recommended sequence (corrected)

1. **Event-driven PEAD/revision-drift pod** — data exists, backtestable, genuinely orthogonal, cheapest. Build
   `event_pod.py`, backtest orth-to-ensemble, forward-ledger. *(First, smallest, highest-confidence.)*
2. **Sector-rotation pod** — promote the eval `_cross_sector_series` to PIT + forward-ledger; the real
   diversifier, backtestable now. Cross-asset TSMOM (the crisis hedge) is the bigger follow-on needing new data.
3. **Options-flow/vol pod** — start the snapshot archiver now (cheap) so forward history accrues; defer the
   scored/backtested version until the data matures or a pod-1/2 win justifies buying options history.

## Sources
- [Tian & Wu — Cross-Sectional Variation of Option-Implied Volatility Skew (Management Science)](https://pubsonline.informs.org/doi/10.1287/mnsc.2023.4872) · [SSRN](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3707006)
- [Fu et al — Option-Implied Volatility Measures and Stock Return Predictability](https://eprints.lancs.ac.uk/id/eprint/80351/2/JoD_1_.pdf)
- [Johnson & So — Why does the option-to-stock volume ratio predict stock returns? (JFE)](https://www.sciencedirect.com/science/article/abs/pii/S0304405X16000167)
- [PEAD: the anomaly that refuses to die](https://alpha-suite.org/blog/post-earnings-announcement-drift) · [Reviving PEAD with machine learning (2025)](https://www.sciencedirect.com/science/article/abs/pii/S1544612325020057) · [Surprising facts on PEAD (Alpha Architect)](https://alphaarchitect.com/new-facts-for-post-earnings-announcement-drift/)
- [Moskowitz, Ooi, Pedersen — Time Series Momentum (JFE)](https://www.sciencedirect.com/science/article/pii/S0304405X11002613) · [Cross-asset signals and time-series momentum (JFE 2019)](https://www.sciencedirect.com/science/article/abs/pii/S0304405X19302156)
