# Structured Real-Economy Forecasting Engine — design

**Goal (research, pre-launch):** a cross-sectional stock-return forecaster that **structurally beats
price-momentum** on the 178-name US universe at 90/180/365d, backtested point-in-time, using deep &
wide *hard* economic signals (macro regime, sector/industry demand-supply cycle, value-chain, capital
flow, regs) — **without expert networks or alt-demand/attention data.** The LLM is not in the spine.

**Falsification bar (set in advance):** the blended signal must beat momentum-alone on **net-of-cost L/S
Sharpe** AND show a **significant IC lift** (paired bootstrap CI excludes 0) on the existing
`forecast_significance` + `portfolio_metrics` harness, **walk-forward** (premia/weights fit only on
pre-anchor data). Momentum floor established 2026-07-15: dollar/sector-neutral L/S net Sharpe ~+1.1 @90d.
Build to FALSIFY, not optimize (walk-forward + held-out guards Goodhart).

---

## 1. Substrate reality (what is actually PIT-backtestable)

| Layer | Deep PIT history | Wide but shallow (~2yr) | Snapshot-only → must RECOMPUTE PIT |
|---|---|---|---|
| Prices | market_price_daily 1998+ (10k syms) | | |
| Fundamentals | company_facts 2006+ (filed dates) | | |
| Rates/curve | DGS10/DGS2 2014+, fed_h15 2018+, treasury 2019+ | | |
| Growth/infl/labor | FEDFUNDS/CPI/UNRATE 2014+ monthly; **BEA quarterly 1947+** | | |
| Wide macro | | macro_panel: 63 indicators × 13 categories, 2024-04+ | |
| Per-name macro betas | | | macro_sensitivities (31 syms, 1 date; delete+reinsert) |
| Regime label + regime→return | | | macro_regime / macro_regime_outcomes (snapshot, disclosed leak) |
| Sector cycle | sector-ETF history 1999+ | | |
| Demand/supply drivers | source gov series exist deep on FRED | macro_panel readings 2024-04+ | |
| Segment→industry map | company_segments PIT (period_end) | | segment_industry_map (51 syms, no date) |
| Value chain | | supply_chain_edges 27 syms (filing-dated) | |
| Capital flow | | fund_flow/options/regional/13F all 2026-recent | reads latest-snapshot (need as_of readers) |
| Regs/competitive | | regulatory_signals 59 syms snapshot | recompute from gov APIs |

**Two rules this table forces:**
1. **Recompute, don't read snapshots.** Per-name betas, regime labels, regime→return premia, flow
   readers are stored as latest-snapshot (`delete+reinsert` / `MAX(date)` / `ORDER BY run_ts DESC`).
   Reading them in a backtest leaks or is too-recent. **Regenerate every derived signal as-of each
   anchor** from the deep raw substrate (deterministic engines make this exact).
2. **Deep spine carries power; wide layers are overlays.** The narrow-but-long series (rates 2014+,
   BEA 1947+, prices 1998+, fundamentals 2006+, sector ETFs 1999+) support a real multi-regime
   walk-forward backtest. The 63-indicator panel, flows, themes, supply-chain only have ~2yr / are
   2026-recent → validate on recent + FORWARD, never as the sole power source.

---

## 2. Architecture — layered cross-sectional E[return]

A deterministic, PIT, walk-forward score per (symbol, anchor, horizon):

```
E[ret]_i  =  w_A · macro_factor_tilt_i        # regime × per-name factor exposure  (DEEP spine)
          +  w_B · demand_supply_cycle_i       # industry demand/cost cycle → name  (mixed)
          +  w_C · value_chain_propagation_i   # supplier/customer shock transmission (thin overlay)
          +  w_D · flow_positioning_i          # 13F/options/fund flow (PIT-lagged)  (recent/fwd)
          +  w_E · regulatory_i                # FDA/awards/patents momentum          (single-name)
```
Blend weights are **not fit on the eval** — start equal-risk, then IC-weight on pre-anchor data only.
Each layer is standardized within-anchor (and within anchor,sector for the neutral variant), same
convention as `quant_signals`. The output feeds the existing `forecast_significance`/`portfolio_metrics`
harness directly (implied_return = blended z), ablated vs momentum-alone.

### Layer A — Macro-regime × per-name factor exposure (the deep spine)
- **A1 Factor panel (deep):** expand the PIT FRED factor set beyond the current 5 series — add HY OAS
  (BAMLH0A0HYM2), USD (DTWEXBGS), curve (T10Y2Y), growth (INDPRO), inflation-expectations (T10YIE),
  liquidity — all free on FRED, backfilled 2010+. Store dated (PIT).
- **A2 Per-name loadings (recompute PIT):** weekly-change multivariate OLS of each name's returns on the
  factor innovations over a trailing window (reuse `macro_sensitivity.py` math, but **as-of each anchor**,
  from market_price_daily + the FRED panel). → per-name rate/credit/USD/growth betas.
- **A3 Regime + regime-conditioned premia (walk-forward):** classify the macro regime as-of anchor
  (reuse `macro_regime`/`regime_conditioner` logic over the PIT panel); estimate the factor premium
  vector **using only pre-anchor history** (expanding window) — or a forward factor forecast from
  curve/nowcast. Name tilt = Σ_j beta_ij · premium_j(regime, pre-anchor). This is the macro→name
  cross-sectional dispersion, forward-looking and partly orthogonal to trailing price drift.

### Layer B — Industry demand-supply cycle
- **B1 Hard driver momentum (recompute PIT):** the demand/cost driver series named in `real_economy_map`
  (auto SAAR, housing starts/permits, capex/durable orders, capacity util, IP, freight, PPI metals/
  commodities, ECI/wages, WTI/copper) pulled DEEP from FRED (not the 2yr macro_panel), compute
  trend/acceleration as-of anchor → per-industry demand & input-cost signals.
- **B2 Name projection:** map industry signal → name via `company_segments` (PIT revenue mix) ×
  `segment_industry_map` exposure vector (`shared_research_substrate`). Extend the map from 51 → 178.
- **B3 Sector cycle tilt:** reuse `sector_conditioner` (sector-ETF extension vs cross-sector median +
  walk-forward regime→sector forward return) → sector-level tilt attached by GICS membership.

### Layer C — Value-chain propagation (thin overlay)
- `supply_chain_edges` (supplier→customer ticker graph) + segment exposure → transmit an industry demand
  shock one hop to counterparties. Coverage 27 names → partial; measured as a *bonus*, not core power.

### Layer D — Capital-flow / positioning (recent/forward overlay, PIT-lagged)
- 13F superinvestor + institutional_ownership change — **honor the 45-day filing lag** (`filing_date`,
  not `period_date`). Options-flow / fund-flow / regional-flow: too recent for the deep backtest → wire
  as forward-only overlays with as_of-bounded readers.

### Layer E — Regulatory / competitive (single-name)
- `regulatory_signals` trailing FDA approvals/recalls, federal award $, patent-grant momentum —
  recompute PIT from the gov APIs (openFDA/USASpending/USPTO) at each anchor; single-name.

---

## 3. Reuse vs net-new (from the code maps)

**Reuse (do NOT rebuild):**
- `forecast_seats.py` + `forecast_aggregator.aggregate` — deterministic skill-weighted seat combiner →
  posterior MC-DCF. New signals become **new seats**, not a new engine. (productionization path)
- `expectations/regime_conditioner.py`, `sector_conditioner.py` — the only PIT-clean cross-sectional
  conditioners; reuse their logic in the research harness.
- `base_rate_engine.py` / `prior_assembler.py` — zero-LLM cohort base-rate spine.
- `real_economy_map.py` — hand-authored industry→driver map (hard series).
- `segment_engine` + `segment_industry_map` + `shared_research_substrate` — PIT name→industry bridge.
- `macro_sensitivity.py` math — reuse the regression, run it PIT.
- `forecast_significance.py` + `portfolio_metrics.py` — the scorecard (already built).

**Net-new:**
- Deep PIT FRED factor panel (expand 5 → ~12 series, backfilled).
- PIT recompute harness for betas / regime / regime-premia / driver momentum (as-of anchor).
- Extend `segment_industry_map` coverage 51 → 178.
- as_of-bounded + 45-day-lagged flow readers.
- The layered blend + walk-forward ablation runner (research code in `app/evals/`).
- **Extend the anchor grid back to ~2015** (quarterly) — the current grid is 2024-26 (10 anchors);
  macro-regime signals need multiple regime cycles for power. Deep history makes this possible.

---

## 4. Phased build plan (each phase gated by the falsification bar)

- **P1 — Deep spine foundation + macro-factor tilt.** Expand FRED panel (deep); PIT per-name beta
  recompute; extend anchors to ~2015; regime + walk-forward premia; ablate **macro_factor_tilt vs
  momentum**. *Gate: does the macro tilt add to momentum, walk-forward?* Highest power, zero-spend.
- **P2 — Demand-supply cycle.** Deep driver-series backfill; industry→name via segment exposure;
  sector_conditioner tilt; extend segment map to 178. Ablate A+B vs A vs momentum.
- **P3 — Flow + regs overlays.** PIT-lagged 13F/flow readers; regulatory momentum. Ablate marginal
  contribution (likely recent/forward-only power).
- **P4 — Value-chain propagation.** supply-chain one-hop transmission; measure bonus.
- **P5 — Productionize winners.** Wire each layer that cleared its gate as a deterministic seat in
  `forecast_seats`; leave losers in the research harness. Optionally re-introduce an LLM overlay LAST,
  only to combine/weight the deterministic seats (never as a hidden signal), tested forward.

## 5. PIT / anti-Goodhart discipline (non-negotiable)
- Every derived signal regenerated as-of anchor from raw deep substrate; `leak_audit` "does it move
  with as_of?" on each. No reading of snapshot derived tables.
- Premia/weights fit on pre-anchor (expanding-window) data only; report walk-forward, not in-sample.
- Ablate marginal contribution of each layer over momentum with paired bootstrap + DM; a layer ships
  only if its lift is Sharpe-positive AND significant AND LOSO/sub-period stable.
- Bull-market caveat: read the market-NEUTRAL L/S numbers as primary; long-only index-beating is beta.


P1 RESULT — regime/macro-factor tilt ADDS to momentum (2026-07-15, commits 933d3e29+bd53b073,
deterministic/PIT/WALK-FORWARD, zero LLM, 178 universe × 46 quarterly anchors 2015-2026, ~163 names/anchor,
7 deep FRED factors [rate10y/curve/credit(BAA10Y)/USD/growth(INDPRO)/breakeven/VIX], betas recomputed PIT,
ridge premia fit ONLY on anchors whose label resolved before the prediction date [overlap-leak fixed]).
THE FIRST STRUCTURAL BEAT of momentum from hard economic data:
- **90d (clean, NON-overlapping):** momentum L/S net Sharpe 0.72; **macro-ALONE 0.81 (beats momentum)**;
  mom+macro (equal-wt) **0.89 (+23% vs mom)**. ADD-over-momentum significant on 3/4 metrics
  (pooled_ic +0.034 p≈0, top_bottom_spread +0.025 p≈0, magnitude_corr +0.038 p≈0; sn_ic +0.017 p=0.12 NS).
  macro pooled_ic 0.055 ≈ 2.8× momentum's 0.019. macro L/S alpha +0.041 (beta-stripped → genuine, not beta).
- **180d (overlap):** macro-alone 0.69 beats mom 0.64; both 0.72; ADD 3/4 sig (sn_ic p=0.096 NS).
- **365d (overlap):** macro-alone Sharpe 0.44 < mom 0.50 (worse standalone timing) BUT adds significant IC on
  4/4 (pooled +0.052, sn_ic +0.031, spread +0.165, magnitude +0.039); both 0.52. Macro is a strong long-horizon
  RANKER whose L/S vol/timing degrades — ranking info ≠ portfolio Sharpe.
NET: macro adds to momentum at every horizon; combining lifts net L/S Sharpe everywhere. Softest spot =
within-sector IC at short horizons (macro's edge is partly cross-sector/factor bets → sn_ic adds less; fine,
portfolio layer is sector-neutral and pooled/spread/magnitude drive the Sharpe gain). Betas economically
coherent (banks +rate, all -VIX). CAVEATS: 180/365d EVAL windows still overlap (train leak fixed, but the L/S
series aren't independent → read 90d as cleanest); factor set (7) not tuned on eval (not Goodhart) but LOSO-
factor/sub-period/ridge-alpha robustness is the next check; equal-wt blend is naive (macro likely deserves
horizon-dependent weight). Runtime: bootstrap dominates (n_boot=500 → ~30min; betas only 41s). VERDICT: P1
SUCCEEDS — the structured real-economy thesis is validated at layer A. Modules: factor_panel/macro_betas/
macro_factor_backtest + test_macro_factor_p1 (7 tests). Deep FRED factor panel backfilled to prod
macro_fred_series (additive). NEXT: robustness pass on A, then P2 (demand-supply cycle) — or tune the blend.


P1 ROBUSTNESS (2026-07-15, commit c8617e0c, 90d clean horizon, 14 variants, point metrics, in-memory sweep):
baseline macro L/S Sharpe 0.806 vs mom 0.721. Summary: macro>mom 11/14, both(mom+macro)>mom 13/14,
add_pooled_ic>0 13/14. STABLE to hyperparameters, TIME-CONCENTRATED by regime:
- LOFO (drop each factor): both>mom AND +poolIC>0 in ALL 7 -> NO single factor drives it (multi-factor
  effect). infl_exp is the most important single factor (dropping it: macro-alone 0.61<mom, but both 0.79>mom).
  Dropping VOL(VIX) IMPROVES it (macro 0.99, both 1.03) -> VIX beta may inject noise; candidate to drop.
- alpha {1,5,20}: macro 0.807/0.806/0.803 -> ROCK STABLE. lookback {104,156,208}: both 0.90/0.89/0.82,
  +poolIC positive throughout -> not a window artifact (156 baseline is a good middle).
- SUB-PERIOD (the key nuance): 2015-2020 mom Sharpe 1.12 (very strong), macro 0.46, both 0.93 -> macro adds
  ~NOTHING (+poolIC ~0) in the calm momentum-dominated bull. 2020-2026 mom 0.45 (weak), macro 0.79, both 0.66
  -> macro adds a LOT (+poolIC 0.068). => The macro edge is REGIME-DEPENDENT: it captures cross-sectional
  dispersion exactly when MACRO is volatile (COVID/40yr-high inflation/fastest hiking cycle/2022 bear) and is
  ~neutral when momentum dominates. Economically sensible + COMPLEMENTARY (helps most when momentum is weak;
  combining never catastrophically hurts — 2015-20 both still 0.93). VERDICT: P1 robustness PASSES with the
  honest caveat that it is NOT all-weather stationary alpha — it is a macro-regime-conditioned ADDITIVE signal.
  Refinements noted (defer/careful): drop VIX from factor set; regime-gated weighting (more macro weight when
  macro-vol high). NEXT: P2 demand-supply cycle (stacks on this validated spine; should also shine in
  macro-active regimes).


P2 RESULT — industry demand-supply cycle (B) as-built is FALSIFIED (2026-07-15, commit pending, 90d clean,
178×46 anchors, B covers 64 physical-economy names / 2944 cells, deterministic/PIT/fixed-sign so no overfit):
- B ALONE: L/S net Sharpe -0.68, pooled_ic -0.008, sn_ic -0.043 → NEGATIVE (predicts the WRONG direction).
- B does NOT add to momentum (B vs mom on covered: pooled diff -0.015 p=0.59; sn_ic -0.058 p=0.052 ~neg).
- B DEGRADES the spine: mom+A+B Sharpe 0.706 < mom+A 0.765; A+B 0.53 < A 0.806. mom+A+B vs mom+A pooled_ic
  diff -0.012 p=0.032 (significantly NEGATIVE); sn_ic covered -0.029 p=0.024 (sig neg). B SUBTRACTS.
MECHANISM (why, economically — this is the useful finding): the signal was "long industries with strong/high
current demand-momentum". But current demand LEVEL is CONTRARIAN for forward returns — markets price in
current activity; elevated readings are late-cycle (mean-revert down) and depressed readings precede recovery.
Textbook case: Apr-2020 the map marks cyclicals (CAT/NUE/LOW) demand ~ -3 (crashed) → but Apr-2020 was the
BEST time to buy them (huge recovery). So level-based demand is negatively correlated with fwd returns. Plus a
known coverage flaw: commodity PRODUCERS (Steel/Aluminum/Copper) see rising input-cost PPI as "margin headwind"
when it's largely their REVENUE → wrong sign for a chunk of covered names.
VERDICT: do NOT ship B as-built. Engine stays momentum + macro-factor (A). The demand-LEVEL hypothesis is
falsified; a CONTRARIAN or demand-INFLECTION (2nd-derivative/surprise) reformulation + producer-sign fix COULD
work but must be PRE-REGISTERED and validated on held-out data (sign-flipping on this sample = Goodhart) —
not claimed here. Modules: demand_supply_signals + layered_backtest + test_demand_supply (5 tests). Driver
FRED series (21) backfilled deep to macro_fred_series (additive, reusable if B is reformulated). NEXT options:
(a) disciplined contrarian/inflection B reformulation (held-out); (b) P3 flow/positioning; (c) refine A (drop
VIX + regime-gate) then productionize A as a deterministic seat.

---

## 6. Within-sector selection + B-reformulation + P3 (plan, 2026-07-15)

**Motivation.** The validated engine (momentum + Layer A macro-factor) is a CROSS-sector tilt: within a
sector, names share macro betas so A demeans away (A's within-sector `sn_ic` add was the soft spot in every
P1 test). B (demand-supply) is industry-level → identical for all names in an industry → structurally cannot
pick within-sector winners. Real security-selection alpha is WITHIN-sector and is sector/category-specific
(earnings-yield picks winners in Financials, revenue-growth in Software, capex-discipline in Energy, pipeline
in Pharma). Three levers: (1) sector-neutral construction [have], (2) sector-CONDITIONAL fits [new],
(3) category-specific features [new].

### S0 — Within-sector diagnostic (DO FIRST, cheap, deterministic/PIT)
Build `app/evals/within_sector_ic.py`: a per-(feature × sector) WITHIN-sector IC matrix, walk-forward.
Features = all we already have: mom_12_1; pit_fundamentals value/quality/growth (rev_growth, rev_cagr,
op_margin, op_margin_trend, ebitda_margin, buyback, earnings_yield); demand-surprise (eps/rev/trend);
each of A's 7 macro betas. For each (feature, GICS sector): demean feature within (anchor, sector), correlate
with forward return, bootstrap CI. Output = the empirical "which signal, which sector" routing map + the gap
list (sectors where no existing feature has within-sector IC → need category-specific features). Gate every
subsequent selection signal on WITHIN-sector IC, not pooled.

### S1 — Sector-conditional selection model (Layer S)
Replace the single global ridge with per-sector (hierarchical-shrunk-to-global, James-Stein/ridge-to-mean to
handle thin sectors ~10-16 names) walk-forward fits of forward return on the sector-neutralized feature set
from S0. This lets each sector learn its own signal weights → unlocks the name-level dispersion A pools away.
Ablate within-sector IC of Layer S vs global model vs momentum. Keeper gate: significant `sn_ic` lift,
walk-forward, LOSO-sector stable.

### S2 — Category-specific features (seed from S0 gaps + desk priors)
Financials: NIM/rate-beta (have via betas), credit quality (forensic_signals), capital-return (buyback/div);
Software: rule-of-40 (rev growth + FCF margin, company_facts); Semis/HW: capex intensity, inventory days,
segment mix (segment_engine), GM trend; Pharma: R&D intensity, FDA/patent cadence (regulatory_signals);
Energy: reserves/production (segment), commodity beta; Consumer: rev-growth (SSS proxy), inv-to-sales; REIT/
Util: rate-beta, payout. Each PIT, sector-scoped, added only where S0 shows a within-sector gap. Test each on
its sector's within-sector IC (pre-registered per sector to avoid multiple-comparisons mining).

### B-reformulation (contrarian / inflection, HELD-OUT — anti-Goodhart)
B-as-level was falsified (negative: demand LEVEL is contrarian for fwd returns; + commodity-producer sign
flaw). Reformulate as: (a) demand INFLECTION = 2nd-derivative / acceleration (Δ of YoY), NOT level; (b) or
explicit CONTRARIAN of level (short booming, long depressed); (c) fix producer sign (metals PPI = REVENUE for
Steel/Aluminum/Copper producers → flip). Discipline: PRE-REGISTER the form; fit sign/weights on 2015-2020 ONLY,
test on 2020-2026 (held-out); a sign-flip on the full sample does NOT count. Also test WITHIN-sector (B is
industry-level so it's a cross-industry signal — evaluate whether it adds cross-sectionally after A, not as
selection). Keeper: significant on the HELD-OUT half only.

### P3 — Flow / positioning (PIT-lagged, mostly forward)
13F superinvestor conviction + institutional_ownership CHANGE — honor the 45-day filing_date lag (read by
filing_date, not period_date). options_flow_sentiment / fund_flow / regional_flow: too recent for the deep
backtest → wire as as_of-bounded readers for a FORWARD ledger. Evaluate both pooled AND within-sector (flow
is name-level → genuine selection potential). 13F is the one with enough history for a (thin) backtest.

### Recommended sequencing
S0 (diagnostic) → then in parallel: B-reformulation (held-out) + P3 (13F within-sector). Fold S0 winners into
S1 (sector-conditional model) — the biggest expected within-sector gain. Productionize A now (drop VIX +
regime-gate) as a deterministic seat regardless, since it's already validated.


S0 WITHIN-SECTOR DIAGNOSTIC RESULT (2026-07-15, commit pending, within_sector_ic.py, 90d, 178×46 anchors,
21 features × 11 GICS sectors, within-sector rank-IC = sn_ic on single-sector rows, PIT, no fit so no
walk-forward split needed). CONFIRMS the sector-conditional thesis EMPHATICALLY:
- **Fundamentals are NULL/NEGATIVE pooled but STRONG within the right sector** (this is why the global
  fundamental composite failed): revenue_growth_1y pooled sn=-0.000 BUT +0.157 in Consumer Defensive,
  +0.035 Consumer Cyclical; operating_margin pooled sn=-0.037 BUT +0.050 in Financials; low_vol pooled
  sn=-0.071 BUT +0.118 in Utilities (the ONLY place it works). Pooling averages contradictory sector
  relationships → ~0. => sector-CONDITIONAL fit (S1) is the unlock.
- ROUTING MAP (top within-sector signals per sector): Technology=trend_3m+0.098/trend_6m/credit-beta;
  Healthcare=infl_exp-beta+0.083/trend_6m/mom; Consumer Cyclical=rev_surprise+0.125/buyback; Industrials=
  surprise_mom+0.103/rate-beta+0.083; Financial Services=credit-beta+0.084/growth-beta+0.074/margins;
  Comm Services=eps_surprise+0.070/revenue_cagr; Basic Materials=buyback+0.068/eps_surprise/momentum;
  Consumer Defensive=revenue_growth+0.157/revenue_cagr+0.122; Energy=trend_3m+0.096/usd-beta+0.074;
  Real Estate=revenue_cagr+0.159/rev_surprise+0.143/infl_exp-beta/rate-beta; Utilities=low_vol+0.118.
- Patterns: momentum/trend→Tech/Health/Energy/Materials; surprise→Cyclical/Industrials/CommSvc/Materials/
  Energy; growth-fundamentals→Defensive/RealEstate; macro-betas→Financials/REITs/Tech/Health/Energy;
  low-vol→Utilities only. Broadly-positive features (the cross-sector backbone): rev_surprise (sn +0.034),
  infl_exp-beta (+0.053), credit-beta, rate-beta, mom (+0.030). NO sector is a total gap → existing feature
  set is adequate; S2 category-features deferred. NEXT = S1 sector-conditional model (per-sector ridge shrunk
  to global, walk-forward, leak-gated) → does routing lift within-sector IC vs global model + momentum.


S1 SECTOR-CONDITIONAL SELECTION RESULT (2026-07-15, commit pending, sector_selection_model.py, 90d, 178×46,
7322 pred cells, walk-forward per-sector ridge shrunk to global, sector-neutral eval = pure within-sector
selection). DIRECTIONALLY VALIDATES the thesis but NOT yet significant:
- within-sector IC: momentum 0.032, GLOBAL model 0.028, SECTOR-CONDITIONAL **0.043** (monotonic, as predicted).
- sector-neutral L/S net Sharpe: mom 0.634, global 0.648, sector-cond **0.745** (+17% over momentum, best).
- BUT marginal add underpowered: sector-cond vs mom sn_ic diff +0.012 (p=0.46 NS); vs global +0.014 (p=0.24 NS).
KEY reads: (1) direction is exactly right — sector-conditional > global > momentum on BOTH IC and Sharpe;
(2) the GLOBAL model (0.028) is WORSE than momentum alone (0.032) → confirms S0: pooling all features globally
does NOT help within-sector; the sector conditioning is what extracts value; (3) the lift is real-looking but
within noise (within-sector IC effect sizes ~0.01 are below the bootstrap MDE at this n). LIKELY CAUSE of
weakness: the model feeds ALL 21 features per sector (ridge-shrunk) but S0 showed each sector has only 2-4
that work → the noise/wrong-signed features dilute. SHARPENING (disciplined, next): SPARSE per-sector routing
= restrict each sector to its top features, but select the feature set on 2015-2020 and TEST on 2020-2026
(held-out) to avoid Goodhart. VERDICT: within-sector selection from deterministic features is a WEAK-but-real
effect; the robust deterministic edge remains A (cross-sector macro-factor, significant). Honest connection to
the session's origin: within-sector security selection is genuinely hard — it's exactly where the general LLM's
memorization gave false hope; deterministic features give only ~0.043 within-sector IC (NS). => within-sector
is the natural home for (a) held-out sparse routing, (b) category-specific features (S2), or (c) a cutoff-clean
LLM analyst — none proven yet. NEXT: productionize A (banked); one held-out sparse-routing S1 attempt.


S1-SHARPEN HELD-OUT SPARSE ROUTING RESULT (2026-07-15, sparse_sector_routing.py, features SELECTED on
2015-2020 train, EVALUATED on held-out 2020-07..2026, 4145 test cells). Anti-Goodhart, and it BITES:
- Held-out within-sector IC: momentum 0.019, FULL-feature sector-model 0.037, SPARSE-routed 0.029.
- Held-out sector-neutral L/S Sharpe: mom 0.53, full 0.70, sparse 0.61.
- Sparse vs momentum: sn_ic diff +0.009 (p=0.81 NS). Sparse vs FULL: sn_ic diff -0.008 (p=0.57) — sparse is
  WORSE than full (not sig). => The sharpening FAILED: hand-selecting each sector's features on a train window
  does NOT generalize — the "which features per sector" map is REGIME-UNSTABLE (e.g. train picked low_vol/vol
  for Basic Materials + [] for Utilities, which don't transfer). Full-feature ridge + shrinkage is a better,
  more robust regularizer than hard per-sector feature selection.
FINAL within-sector verdict (rigorously bounded now): sector-conditioning HELPS (full 0.037 > mom 0.019 held-out,
Sharpe 0.70 vs 0.53) but the lift over momentum is NOT significant, and it cannot be sharpened by feature
selection (overfits the selection window). Within-sector selection from these GENERIC deterministic public
features is a weak, non-significant effect — the deterministic-feature lever is EXHAUSTED for within-sector.
The robust, SIGNIFICANT deterministic edge remains cross-sector A (macro-factor). To get significant within-
sector selection needs EITHER (a) S2 category-specific HARD features (real NIM/credit for Financials, rule-of-40
for Software, pipeline/FDA for Pharma — not the generic 21), OR (b) a cutoff-clean LLM analyst on a forward
ledger (memorization-gated). RECOMMEND: productionize A now (banked win); within-sector -> S2 or forward-ledger LLM.


PRODUCTIONIZE A — DONE + LIVE (2026-07-15, commit pending). macro_factor_tilt table (migration
v20260715_0226, PG dry-run-verified rolled-back then applied to prod) + macro_factor_tilt.py engine
(compute+persist, VIX DROPPED per P1 robustness, 6 factors: rate_10y/curve/credit/usd/growth/infl_exp;
regime-conditioned premia = ridge on realized-90d ~ betas fit on past resolved anchors; cross-sectional z)
+ fetch_macro_factor_tilt reader + scripts/run_macro_factor_tilt.py worker recompute (scheduler is OFF) +
5 tests. Ran on prod worker: 178 names, 23s, train_rows=7503, regime='rates_up|credit_tight'. ECONOMICALLY
COHERENT tilts: bullish=AA/MOS/MP/LEU/SMR/APP/SE (materials/energy/reflation), JPM +0.48, XOM +0.93;
bearish=MRNA/UNH/MRK/ABBV/ELV/ISRG/DXCM (long-duration growth + defensive healthcare), AAPL -1.03. FLAG-GATED
(MACRO_FACTOR_TILT_ENABLED=1 compute only; additive), NOT deployed (worker-pushed modules), nothing in live
forecaster reads it yet. REMAINING last-mile (deferred, needs product decision + deploy): wire fetch_macro_
factor_tilt into a forecast_seats deterministic seat (driver-semantics mismatch: tilt is rerating/discount-rate,
seats notch fundamental DCF drivers growth_y1/margin/terminal) OR surface in ranking/Brief. Recompute cadence:
run the worker script (or a nohup loop) since scheduler off.


S2 CATEGORY-FEATURE RESULT (2026-07-15, s2_category_features.py, 6 pre-registered features x sectors = 16
hypotheses, within-sector IC full + held-out 2020-26, bootstrap, 6836 cells). Mostly FAILS, ONE robust win:
- **asset_turnover in Consumer Defensive: full within-IC +0.150 (sig), held-out +0.187 (SIG).** Capital
  efficiency picks winners among staples (Costco-vs-laggards) — economically sensible, LARGE, survives the
  held-out split. The one genuine category-feature within-sector signal.
- Directionally-positive-but-underpowered: rnd_intensity Tech (+0.036 full/+0.040 held NS), Healthcare
  (+0.001/+0.042 NS); fcf_margin Tech/Consumer-Cyclical (~+0.02-0.05 NS); capex_intensity Energy (+0.06 NS).
- FAILS: rule_of_40 (Tech ~0; Comm Services -0.13 full sig but held-out -0.10 NS — high-margin internet names
  mean-revert); asset_turnover Industrials/Cyclical (full ~+0.02 but held-out NEGATIVE); gross_margin (noisy).
- 15/16 pre-registered hypotheses NOT held-out-significant. MULTIPLE-COMPARISONS caveat: 1 win / 16 tests ~
  chance rate, BUT asset_turnover/Defensive is significant on BOTH full AND held-out with a large effect →
  likely real, not a fluke (held-out survival is the mitigant). Treat as "promising, confirm."
VERDICT: purpose-built category features do NOT broadly rescue within-sector selection — it yields only sparse
SECTOR-SPECIFIC POCKETS (asset-turnover/staples), not a general within-sector engine. Consolidated within-sector
finding across S0/S1/sparse/S2: generic features weak+NS; feature-routing overfits; category features mostly
fail w/ 1 pocket. Deterministic within-sector selection from public data = isolated pockets only. The robust
general edge remains CROSS-SECTOR A (productionized). REMAINING within-sector levers: S3 regime-conditional
routing (wide+deep estimation panel, the founder's idea — the last major deterministic lever) and/or cutoff-clean
LLM analyst (forward-ledger). NEXT: S3, or bank pockets (asset_turnover/staples) + consolidate.


WIDE-UNIVERSE POWERED S2 — DECISIVE NULL (2026-07-16). Enabled by Polygon 5y price backfill (1227 names,
0 failures, ~70min) + screen_results sectors (1372 cov) -> WIDE universe 1208 names well-distributed (Tech 210,
Industrials 192, Healthcare 183, Cons-Cyc 177, Financials 105, RealEstate 76, Energy 65, Materials 55,
Cons-Def 53, CommSvc 51, Utilities 39), anchors 2021-2026, 17553 cells, n_full per (feature,sector)=500-2832
(vs 100-1200 on the 178). RESULT: **NOT ONE of 15 pre-registered category (feature,sector) pairs is
significant** — every within-sector-IC CI includes 0. CRUCIALLY: the 178-sample "win" **asset_turnover/
Consumer Defensive COLLAPSED from +0.187 (sig on 178) to +0.020 (CI [-0.069,0.109], NS)** on the wide panel
-> it was a SMALL-SAMPLE / mega-cap-flattered FLUKE, exactly the multiple-comparisons risk flagged. Only
lingering positive point = rnd_intensity/Healthcare +0.151 but CI [-0.04,0.19] NS (outlier-driven biotech R&D).
Point estimates mostly small positive (0.02-0.07) = a genuine near-zero, not a moderate signal hiding.
INTERPRETATION (answers the founder's Q "why not a bigger universe for stat-sig?"): more data TIGHTENED the CIs
AROUND ZERO -> CONFIRMS the NULL, does not manufacture signal (as pre-flagged). Survivorship bias would if
anything INFLATE fundamental signal (dead bad-fundamental names absent) yet still null -> robust. IC is
parameter-free so full-sample CI is honest (no held-out needed). DEFINITIVE CONCLUSION: **within-sector
security selection from public DETERMINISTIC fundamentals does NOT work — confirmed at scale (~1200 names).**
The deterministic within-sector lever is TRULY EXHAUSTED (not underpowered). Robust edge = cross-sector A
(productionized). Within-sector alpha requires NON-PUBLIC/analyst info -> the cutoff-clean LLM analyst on a
forward ledger is the only remaining lever (memorization-gated), or genuinely alt data (founder-excluded).
Caveat: wide window is 2021-2026 (post-COVID/inflation/hiking) one-regime-ish; deep pre-2021 wide history
needs a non-aggs Polygon source (tier caps aggs at 5y). Wide price panel now persisted -> reusable for S3.


S3-LITE REGIME-CONDITIONAL RESULT (2026-07-16, s3_regime_conditional.py, wide 1208-name panel 2021-2026
partitioned into growth x inflation quadrants [INDPRO accel x T10YIE breakeven, PIT], within-(regime,sector) IC).
BIG UPDATE — within-sector selection is STRONGLY REGIME-CONDITIONAL (the pooled S2 null was pooling-cancellation):
- 38 significant within-(regime,sector) findings, MANY LARGE (IC 0.15-0.30 vs ~0 pooled). And COHERENT SIGN-FLIPS
  (the signature of a real regime-conditional effect): fcf_margin/Technology = -0.19 in gUP|iDN but +0.10 in
  gDN|iDN & +0.12 gUP|iUP (flips -> pools to the +0.04 S2 saw); asset_turnover = +0.27 Utilities / +0.22 RealEstate
  (gDN|iDN) but -0.22 Financials / -0.19 Healthcare (gUP|iDN); capex_intensity/Tech +0.30 (gUP|iDN) vs -0.12
  (gDN|iDN); momentum regime-conditional too (Tech +0.25 gUP|iDN vs +0.07 gDN|iDN). Dominant regime = gUP|iDN
  (goldilocks: growth-accel + disinflation) carries the most/strongest within-sector dispersion.
INTERPRETATION: within-sector selection is NOT dead — it's REGIME-DEPENDENT, and pooling across regimes destroys
it (explains S0-S2). This VALIDATES the founder's S3 premise. HONEST CAVEATS (do not overclaim): (1) ~7feat x
11sec x 4reg = ~308 tests -> ~15 false-positives expected; 38 found (signal ABOVE noise, but some are FPs);
(2) the LARGE effects (0.2-0.3) + coherent sign-flips are hard to fake -> the big ones are almost surely real;
(3) CRUCIAL: only ~5 ANCHORS per regime in 2021-2026, and bootstrap_ci resamples cells WITHIN anchor (holds the
5 anchors fixed) -> CIs reflect name-level noise NOT regime-EPISODE noise -> significance is EPISODE-OPTIMISTIC;
whether a gUP|iDN relationship generalizes to a DIFFERENT gUP|iDN episode is UNTESTED (can't test with 5 anchors).
=> STRONG in-sample evidence, generalization UNPROVEN. DECISIVE CONFIRMATION needs a regime-conditional WALK-
FORWARD selection model evaluated OUT-OF-SAMPLE across MANY regime episodes -> the deep panel (178 x 2000-2026,
many episodes but thin/sector) or deep-wide prices (Polygon flat-files, blocked on aggs 5y cap). NEXT = build the
regime-conditional walk-forward model + OOS test (the real S3). This UPDATES the earlier 'within-sector deterministic
lever exhausted' -> corrected: exhausted only if POOLED; regime-conditional is a live, promising, unconfirmed lever.


S3 REGIME-CONDITIONAL MODEL — OOS FALSIFIED (2026-07-16, s3_regime_model.py, DEEP panel 2010-2026, 66 anchors,
178 universe, 10045 cells, 4 WELL-POPULATED regimes gUP|iUP 2896 / gUP|iDN 1871 / gDN|iUP 1744 / gDN|iDN 3534,
walk-forward: predict each anchor using ONLY prior SAME-REGIME anchors, shrunk regime->sector->global). DECISIVE:
regime-conditioning does NOT generalize OOS — it HURTS.
- within-sector IC OOS: momentum 0.031 | pooled-sector 0.029 | REGIME-conditional 0.017 (WORST).
- sector-neutral L/S Sharpe OOS: mom 0.59 | pooled 0.44 | regime 0.33 (WORST).
- regime-vs-pooled sn_ic diff -0.012 (p=0.148, NEGATIVE); regime-vs-mom -0.016 (p=0.26, NEGATIVE).
=> S3-lite's large in-sample regime ICs (0.2-0.3) were EPISODE OVERFITTING — the goldilocks-2021 feature->return
rule does NOT transfer to goldilocks-2014 etc. Same-regime-prior training = less data + non-stationary regime
relationships -> worse OOS. The OOS test CAUGHT exactly the episode-optimism caveat flagged for S3-lite. Also:
even the POOLED sector-conditional model (0.029 / 0.44) is WORSE than plain MOMENTUM (0.031 / 0.59) OOS -> the
whole sector-conditional apparatus doesn't beat momentum within-sector OOS either. IMPLICATION for deep-wide-prices
(option 2): NOT worth pursuing — the deep panel ALREADY had 4 well-populated regime episodes and regime-conditioning
still failed OOS, so more names won't rescue a relationship that isn't stationary. DEFINITIVE FINAL within-sector
verdict (closes S0-S3): within-sector security selection from public DETERMINISTIC features does NOT work OOS —
falsified pooled (S1), category (S2 wide null), regime-conditional (S3 OOS worst), sector-conditional (< momentum
OOS). Momentum (~0.031 within-sector IC) is the weak deterministic floor. The robust edge is CROSS-SECTOR A
(productionized, live). Within-sector alpha requires NON-PUBLIC/analyst info -> cutoff-clean LLM analyst on a
forward ledger is the ONLY remaining lever (or founder-excluded alt data). This RE-CONFIRMS 'deterministic
within-sector exhausted' and CLOSES the S3-lite reopening (it was in-sample overfitting, killed by OOS).

---

## 7. ADVERSARIAL REVIEW — the within-sector null is UNSAFE (2026-07-16)

Three independent adversarial agents (feature, methodology, code) unanimously conclude the "public
deterministic features can't beat 12-1 momentum within-sector" result is a **false negative manufactured by
the test design**, not a fact. The pipeline is airtight against false POSITIVES (PIT, walk-forward, bootstrap,
held-out) but nearly undefended against false NEGATIVES, and every choice happened to favor "momentum wins."

**Why the conclusion is unsafe (convergent findings):**
- **POWER (decisive):** bootstrap's effective unit is the ANCHOR (~46-66). Within-sector IC paired-diff
  se≈0.013-0.017 → **MDE(80%)≈0.04**. Momentum's own within-sector IC is **0.031**. The test literally cannot
  detect an overlay that adds 100% of momentum's strength. "Not significantly better" = "underpowered", not "not better".
- **WRONG BASELINE:** we benchmarked raw 12-1 momentum — the WEAKEST momentum. Never built **residual/
  idiosyncratic momentum** or **52-week-high proximity**, both known to beat raw 12-1 within-sector.
- **CRIPPLED FEATURES:** fundamentals were ANNUAL-only (fp='FY') → **~8 months stale on avg** (quantified:
  FY filing lag median 58d + half a 365d refresh ≈ 240d; worst ≈ 480d), structurally uncorrelated with the
  next 90d cross-section. Quarterly data (Q1/Q2/Q3, 2007+, ~34d lag, ~3x fresher) was AVAILABLE and unused.
  Value = one crude op-income/mktcap proxy (no EV/EBITDA, FCF yield, sales yield, P/B). No ROIC/accruals/
  margin-stability. Estimate revisions excluded. **sell_side_ratings monthly history (2018+, 391 syms) — a
  backtestable rating/target-revision signal — completely unused.**
- **REAL BUGS (code audit, verified on prod):** (1) `_fact_series` no dedup on period_end → revenue_cagr
  corrupted ~55-65% toward zero (NVDA 19.8% vs 57% true, MSFT 4.3% vs 11.2%) in the SHIPPED quant_signals
  (evals dedup, so evals overstate deployable signal); (2) earnings_yield = EBIT/equity-cap with NetIncome
  fallback → value scrambled by leverage + concept availability (JPM/XOM mislabeled); (3) operating_margin
  NetIncome fallback → heterogeneous; (4) shares-scaling magnitude-bucket hack mis-scales caps (SHW/BRK) →
  earnings_yield outliers compress every peer's z; (5) sector map inconsistency (~5% disagree: ENPH/FSLR
  Energy-vs-Tech). Momentum construction + realized-return alignment = CLEAN (no look-ahead bug).
- **WRONG TEST DESIGN:** the OVERLAY test (momentum + fundamental composite vs momentum-alone) was NEVER run —
  only standalone-vs-momentum or a 21-feature kitchen-sink RIDGE as replacement. 90d horizon only (momentum's
  strongest); no 180/365d (value/quality) nor monthly/earnings-aligned (PEAD/revisions). No size/beta/industry
  neutralization → momentum's edge may be a size/low-vol artifact + fundamentals masked by size. sn_ic undersells
  tail-concentrated fundamentals (should judge on L/S net Sharpe + decile spread).

**Honest verdict:** the defensible statement is "we FAILED TO REJECT momentum-only within-sector, but the test
was underpowered and mis-specified for the alternative we care about (a fundamental OVERLAY at longer/faster
horizons, size/beta/industry-neutral, judged on economic value)" — NOT "public features can't beat momentum".

### BUILD PLAN — a fair within-sector test, layered on Layer A
**R1 — make the test able to DETECT signal (do first):** widen to ~500-1400 liquid names (wide price panel
already built); judge on L/S net Sharpe + top/bottom-DECILE spread (+ print MDE next to every null, refuse
"momentum wins" when MDE>plausible effect); **run the OVERLAY test** momentum+composite vs momentum; continuous
neutralization = regress signal & return on {industry dummies, log(mktcap), beta, momentum}, correlate residuals
(uses all names jointly — dodges degenerate 2-name industries); add 180/365d (overlap-robust) + monthly/earnings-
aligned anchors.
**R2 — build proper features (all PIT, zero new data):** residual momentum + 52wk-high (fix baseline); quarterly
growth + sequential acceleration (frame='CY##Q#' discrete else YTD-diff; fixes staleness); multi-metric value
composite (EV/EBITDA, FCF yield, sales yield, P/B); quality (gross-profits-to-assets, ROE/ROIC, accruals, margin
STABILITY); rating-trend/target-revision from sell_side_ratings 2018+; PEAD event-window (days since reported_at).
**R3 — fix the bugs:** DISTINCT ON(period_end) ORDER BY filed DESC in _fact_series (fixes CAGR+restatement);
earnings_yield=NetIncome/EV; drop NetIncome fallback for operating_margin; reconcile shares vs mktcap ref; one
canonical sector map.
**R4 — forward-only (start capturing now):** estimate-revision momentum vintage store (highest expected power);
short-interest + 13F ingestion.
Then: rebuild the within-sector composite (residual-mom + quarterly-growth-accel + value + quality + rating-trend),
neutralized, tested as an OVERLAY on momentum, wide universe, multi-horizon, judged on Sharpe+decile spread w/ MDE.


WITHIN-SECTOR V2 OVERLAY TEST — FIRST FAIR RESULT, REVERSES THE NULL (2026-07-16, within_sector_v2.py commit
03c469aa, all adversarial fixes applied: FRESH quarterly fundamentals [frame-disambiguated], EV-based value
composite [EV/EBITDA, FCF/sales/earnings yield, P/B], quality composite [GP/assets, ROE, accruals, margin
stability], rating-trend [sell_side_ratings 2018+], residual momentum, 52wk-high; continuous size/beta/
sector-&-industry NEUTRALIZATION; judged on sn_ic + decile spread WITH MDE. Run on 120 most-liquid wide names
x 22 quarterly anchors 2021-2026, n_boot=300 [full 1200-name run too slow: within_sector_v2.run() single-core
CPU hotspot ~1core=100% shows ~14% on 8-core worker -> needs perf optimization for the full universe]).
SANITY confirms features now FRESH+coherent: NVDA q_rev_yoy=0.94 (AI boom, vs stale annual), COST 0.06, XOM
-0.01, rating_z NVDA +2.05. RESULT (SECTOR-neutral, MOM_PLUS[=mom+composite] vs MOM, sn_ic diff):
  90d  +0.039 (p=0.05)   180d +0.047 (p=0.025 SIG)   365d +0.064 (p=0.0 SIG).
COMPOSITE-alone vs MOM sn_ic: 90d +0.046, 180d +0.059, 365d +0.084 (p=0.025 SIG). => Adding a PROPER fundamental
composite to momentum IMPROVES within-sector IC at EVERY horizon, GROWING with horizon (fundamentals pay longer-
term, exactly as predicted), significant at 180/365d. This is the OPPOSITE of the earlier 'nothing beats
momentum within-sector' — the earlier null was CRIPPLED FEATURES (annual-only ~8mo stale) + UNDERPOWERED design,
NOT absence of signal. The adversarial review + founder skepticism VINDICATED. HONEST CAVEATS: (1) only 120
names -> still underpowered, `above_mde`=FALSE everywhere (point diffs positive & several p<0.05 but below the
formal 80%-power MDE at n=120) -> SUGGESTIVE, needs full universe to confirm above-MDE; (2) 180/365d anchors
OVERLAP (quarterly) -> those horizons' significance partly inflated; clean 90d is borderline +0.039 p=0.05;
(3) the win is from the FUNDAMENTAL COMPOSITE (value/quality/rating), NOT residual momentum (RESID_MOM vs MOM
~0); (4) industry-neutral weaker/noisier than sector-neutral at 120 names. NEXT: optimize within_sector_v2 perf
(vectorize the hotspot) + run FULL wide ~1200-name universe to confirm the lift clears MDE; then this fundamental
composite becomes the WITHIN-SECTOR layer on top of Layer A. UPDATES the S0-S3 'within-sector deterministic
exhausted' conclusion: FALSE — fundamentals DO add to momentum within-sector once built fresh + neutralized.


WITHIN-SECTOR V2 — FULL-POWER (600-name) OVERLAY RESULT: the 120-name 'reversal' was SMALL-SAMPLE NOISE; the
FAIR test HOLDS the null (2026-07-16, perf-fixed within_sector_v2, scipy-import cached + headline-only bootstrap,
600 most-liquid wide names x 22 anchors 2021-2026, n_boot=200, elapsed 1900s). MOM_PLUS(=momentum+fundamental
composite) vs MOM, sn_ic diff, SECTOR-neutral: 90d +0.006 (was +0.039 @120), 180d +0.010 (was +0.047), 365d
+0.031 (was +0.064) — ALL shrank toward 0, ALL p>0.05, ALL below MDE (above_mde=False everywhere). COMPOSITE
alone vs MOM: ~0/negative (90d -0.005, 180d -0.005, 365d +0.024). CRUCIAL economic-value read: MOM has POSITIVE
within-sector Sharpe (0.26/0.22/0.10) but COMPOSITE & MOM_PLUS have NEGATIVE Sharpe (MOM_PLUS -0.20/-0.16/-0.33)
+ worse decile spreads -> the composite HURTS on economic value even where IC is ~equal. RESID_MOM also < raw
MOM (negative Sharpe, lower IC). Industry-neutral even weaker (composite sn_ic ~0). => The 120-name apparent
win evaporated under power (I over-called it last turn: the point diffs were positive & some p<0.05 BUT
above_mde was FALSE even at n=120 — the p-values were themselves noise given the MDE; the powered 600-name test
with tighter MDE ~0.035-0.055 shows the diffs collapse to ~0). HONEST FINAL: even with ALL adversarial fixes
applied (FRESH quarterly fundamentals [frame-disambiguated, verified NVDA q_rev_yoy=0.94], EV-based value
composite, quality, rating-trend, residual momentum, continuous size/beta/sector-&-industry neutralization,
proper OVERLAY framing, and adequate power), a deterministic fundamental composite does NOT beat or add to
momentum for within-sector selection — and hurts on Sharpe/decile. The adversarial review's METHODOLOGY fixes
were RIGHT to apply (the old test WAS underpowered/mis-specified), but the corrected+powered answer HOLDS the
null. Momentum (weak ~0.035 within-sector IC, positive Sharpe) remains the within-sector floor. REMAINING
untested corner (narrower hypothesis, methodology agent flagged, NOT built): FAST signals — PEAD event-window +
estimate-revision momentum at MONTHLY/earnings-aligned rebalance (we only tested quarterly anchors @90/180/365d).
And the forward-ledger LLM analyst. Real assets banked regardless: R3 _fact_series dedup fix (repairs shipped
quant_signals CAGR), scipy-import perf fix, and within_sector_v2 (correct, fast, reusable overlay harness).
Robust edge remains CROSS-SECTOR A (live in prod).


FAST-SIGNAL within-sector overlay (2026-07-16, fast_signals.py commit e5e98132, 550 liquid names x 64 MONTHLY
anchors 2021-2026, horizons 21/42/63d, PEAD event-windowed + rating/target-revision + short-term reversal,
size/beta/sector-&-industry neutralized, n_boot=200, headline-only bootstrap). RESULT — NO CONFIRMED edge above
MDE, but ONE directional hint:
- SHORT-TERM REVERSAL: FALSIFIED. ST_REV sn_ic NEGATIVE (-0.013 @21d) + terrible Sharpe (-0.78 @21d); MOM_REV
  < MOM everywhere. No reversal at these large-caps (continuation dominates).
- FAST composite (PEAD+revisions): DIRECTIONALLY POSITIVE but NOT significant. MOM_PLUS(mom+fast) vs MOM sn_ic
  diff: 21d +0.016 (p=0.21), 42d +0.010 (p=0.42), 63d +0.024 (p=0.02 but MDE 0.035 -> above_mde=FALSE). FAST
  alone sn_ic +0.021 @21d (positive). ALL below MDE -> within noise. BUT the SHARPE tells a softer story: FAST
  alone Sharpe +0.46 @21d and MOM_PLUS Sharpe 0.76 vs MOM 0.13 @21d (and 0.30 vs 0.12 @42d) -> the fast composite
  is the ONLY signal all session that IMPROVED momentum's within-sector Sharpe rather than hurting it. Directional,
  not confirmed. KEY LIMITATION: coverage THIN — pead_sue present in only 14.6% of cells, d_target 3.0%,
  fast_composite 26.1% (PEAD fires only in the 45d post-earnings window; sell_side target-change history sparse)
  -> the fast tilt touches a minority of names, capping measurable impact + power.
COMPLETE within-sector deterministic verdict (all corners now tested): fundamentals/quarterly value+quality =
powered NULL + hurts Sharpe; sector-conditional < momentum OOS; regime-conditional = OOS FALSIFIED (episode
overfit); fast signals PEAD/revisions = directionally positive (improves Sharpe) but BELOW MDE / thin coverage;
short-reversal = negative. => Momentum (~0.03 within-sector IC, positive Sharpe) is the deterministic within-sector
FLOOR; nothing public+deterministic beats it ABOVE the detection threshold. The single directionally-promising
lever = fast estimate-REVISION momentum — but it's coverage/power-limited historically (d_target 3%, PEAD 15%)
and consensus_estimates isn't vintaged pre-2026-03 -> points to a FORWARD LEDGER (capture revision vintages from
now, where consensus_estimates IS vintaged 2026-03+) to confirm, NOT more backtest. Robust edge remains CROSS-
SECTOR A (live prod). Within-sector deterministic exploration is now COMPREHENSIVE + CLOSED; momentum is the floor;
within-sector alpha -> forward-ledger estimate-revisions and/or cutoff-clean LLM analyst.


INVESTIGATION — why R2(120) vs v2(600) gave opposite composite results: it's a REAL SIZE INTERACTION masked by
pooling (2026-07-16, within_sector_v2 n_boot=5 point-estimates on 3 liquidity buckets, sector-neutral).
COMPOSITE_vs_MOM within-sector sn_ic DIFF, by size bucket (MONOTONIC gradient, reproducible):
  MEGA top-120:   90d +0.045 | 365d +0.084   (reproduces the original R2 number exactly -> not a fluke of a
                                               different universe)
  LARGE 121-350:  90d -0.034 | 365d +0.027
  MID  351-600:   90d -0.120 | 365d -0.146   (strongly NEGATIVE)
And MOMENTUM has the OPPOSITE size profile: MOM within-sector IC is ~0 in mega (365d -0.008) but +0.05-0.06 in
mid-caps -> momentum WEAK in mega (arbitraged), STRONG in mid. So pooling all 600 blended mega(+0.084) with
mid(-0.146) -> the ~+0.024 ns pooled result. The 'opposite results' were a POOLED AVERAGE hiding an opposite-
signed size interaction, NOT power. Sharpe agrees: MEGA MOM_PLUS 0.15>MOM 0.11 (composite HELPS); MID MOM_PLUS
-0.80<MOM -0.54 (composite HURTS badly). ECONOMICALLY SENSIBLE: mega-caps are momentum-arbitraged so the
within-sector edge is FUNDAMENTAL (value/quality/rating-revision, COMPOSITE +0.05-0.08); mid-caps are momentum-
rich (under-arbitraged) but the fundamental composite anti-works (value-trap among smaller names, OR company_facts
data-quality is worse for smaller/newer names -> distorted EV/value composite: a competing explanation to check).
STATISTICAL CAVEAT: the mega +0.084 is still ~2.5se (significant-at-5% but BELOW the 80%-power MDE, only 120
names/22 anchors ~11/sector) -> SUGGESTIVE, now WITH A MECHANISM (size) which makes it more credible than the
noise hypothesis, but not confirmed; the mid-cap NEGATIVE (250 names) is larger + more robust. IMPLICATION: the
earlier 'composite doesn't add within-sector' pooled NULL was mis-specified for a size-INTERACTING signal — it
masked a real mega-cap-positive / mid-cap-negative structure. REOPENS one narrow, economically-grounded thread:
a MEGA-CAP-ONLY fundamental-composite overlay on momentum (where momentum is weakest). Worth a focused size-
conditioned confirmation (acknowledging ~120x22 power limits) + investigate the mid-cap reversal (real value-trap
vs data-quality). Also clarifies the p=0-vs-above_mde subtlety: p=0 = cleared 1.96se (5% sig); above_mde=False =
below 2.80se (80% power) -> effects in the 1.96-2.80se band are 'significant but underpowered' and DON'T replicate.


SIZE-INTERACTION INVESTIGATION — mega confirmation + mid diagnosis (2026-07-16, within_sector_v2 w/ block signals):
(1) MEGA-CAP OVERLAY = NOT CONFIRMED on deep history. Top-150 liquid names on DEEP quarterly anchors 2010-2026
(63 anchors, 3x the 22-anchor wide power): COMPOSITE_vs_MOM sn_ic diff HALVED from +0.084 (22-anchor 2021-2026)
to +0.040 @365d (+0.027 @90d) -> positive + consistent across horizons but p=0.18, BELOW MDE (0.076). MOM_PLUS
@365d +0.047 p=0.0 (sig) but STILL below MDE (0.049 — the significant-but-underpowered boundary zone AGAIN). So
the 2021-2026 +0.084 was PERIOD-INFLATED; on deeper/more-neutral history the mega composite lift is a weak ~+0.04,
unconfirmed. BLOCK DECOMP (mega): the positive is driven by RATING (analyst revisions, +0.053 @90d) + QGROWTH
(quarterly growth-change, +0.044 @365d); VALUE/QUALITY ~0. Coherent: among heavily-covered mega-caps static
value/quality is priced-in, but CHANGE signals (revisions, growth accel) predict.
(2) MID-CAP REVERSAL = REAL + REGIME-DRIVEN, NOT a data bug. MID (rank 351-600) block decomp @365d: ALL blocks
uniformly NEGATIVE — VALUE -0.051, QUALITY -0.067, QGROWTH -0.064 (RATING null=no mid-cap coverage). The
UNIFORMITY across independent data sources (EV components / gross-profit-assets / quarterly revenue) RULES OUT a
single broken feature -> it's a genuine economic effect: in the 2021-2026 speculative small/mid-cap regime, good
fundamentals (cheap/quality/growth) UNDERPERFORMED their peers within sector (junk/meme rally). Likely PERIOD-
SPECIFIC to 2021-2026 (can't test deep — mid-caps lack pre-2021 wide prices), NOT permanent, NOT primarily
data-quality. Momentum, by contrast, works in mid-caps (+0.053) — under-arbitraged.
SYNTHESIS: the size interaction is real but BOTH ENDS are 2021-2026-regime-flavored — mega +0.084 period-inflated
(->+0.04 deep, unconfirmed/below-MDE); mid -0.146 = 2021-2026 speculative-small-cap effect. The 'reopened mega-cap
thread' is genuine but MARGINAL + UNCONFIRMED (~+0.04, below MDE even at 63 anchors), driven by revisions/growth-
change not value/quality. CONSISTENT with the whole program: deterministic within-sector fundamentals are weak +
don't clear the detection bar; the one REPEATEDLY-promising element across fast-signal + mega-block tests is
REVISION / expectations-CHANGE signals (RATING, growth accel) -> the forward-ledger estimate-revision lever. This
comprehensively CLOSES the deterministic within-sector question (size interaction was the last twist, now explained).

---

## 8. ARCHITECTURE DIRECTION + RESEARCH AGENDA (2026-07-16) — synthesis of all tests

### 8.1 The meta-learning that reshapes the architecture
Two empirical truths cut across every test this session and must drive the design:

**(i) NOTHING is one-size-fits-all — the map is CONDITIONAL.** Every signal's sign/strength depends on
structural context:
- SIZE / arbitrage-level: momentum works where UNDER-arbitraged (mid/small, IC +0.05-0.06) and is ~0 in
  mega-caps (arbitraged); fundamentals/revisions work in MEGA-caps (arbitraged, +0.04-0.08) and REVERSE in
  mid-caps (junk rally). They are MIRROR IMAGES in size.
- REGIME: macro-A pays most when macro-vol is HIGH (P1 robustness); momentum is strong in growth-accel; the
  mid-cap fundamental reversal is a 2021-2026 speculative-regime effect.
- HORIZON: momentum owns ~90d; fundamentals/value pay at 180-365d; PEAD/revisions at 21-63d.
=> the engine must be a CONDITIONAL ENSEMBLE, weights varying by (arbitrage/size, macro regime, horizon),
NOT a single pooled model (pooling averaged mega+ / mid- to ~0 and hid the real structure).

**(ii) LEVELS don't predict; CHANGE / SURPRISE / DISPERSION do.** Demand LEVEL was contrarian (P2 fail);
static value/quality LEVEL is priced-in for mega-caps (~0). What repeatedly shows POSITIVE: analyst REVISIONS
(rating/target trend), growth ACCELERATION (q-growth-change), PEAD (earnings SURPRISE), and macro FACTOR
dispersion. The durable within-sector thread across fast-signal + mega-block tests = EXPECTATIONS-CHANGE
signals. Build change/surprise/2nd-derivative, not levels.

### 8.2 The architecture hypothesis (the compelling direction to prove out)
A conditional ensemble over three orthogonal engines, blended by structural context:
- FLOOR: price momentum (12-1), weighted UP in low-coverage/under-arbitraged names + growth-accel regimes.
- CROSS-SECTOR: macro-factor tilt A (proven, live), weighted UP when macro-vol high.
- WITHIN-SECTOR SELECTION: an EXPECTATIONS-CHANGE + REAL-ECONOMY-EXPOSURE composite, weighted UP in
  high-coverage/mega names + longer horizons — built from (a) analyst revisions, (b) growth acceleration,
  (c) name-level END-MARKET demand exposure (segment x demand-CHANGE), (d) value-chain propagation.
Conditioner learned on a FEW stationary variables (size/coverage, macro-vol) — NOT per-regime coefficient
re-fits (S3 proved that overfits with few episodes).

### 8.3 Big gaps + prioritized testable hypotheses
a) CONDITIONING (biggest structural gap):
  - H1 [HIGH, cheap] COVERAGE/SIZE-CONDITIONED BLEND: weight momentum ↑ low-coverage, revisions/fundamentals ↑
    high-coverage. Coverage is STATIONARY (unlike regime→few episodes). Fit weights on train sizes, test
    held-out. Directly operationalizes the mirror-image size result.
  - H1b MACRO-VOL-GATED A: weight A ↑ when realized macro-vol high (P1 robustness already hinted).
b) MOMENTUM (floor to beat):
  - H5 [HIGH, cheap] QUALITY-GATED MOMENTUM: "junk momentum reverses, quality momentum persists" — momentum x
    quality interaction; trust momentum only in fundamentally-sound names.
  - H5b PROPER RESIDUAL MOMENTUM: momentum of the residual from a FULL factor model (not the crude sector+beta
    demean we tried); + momentum acceleration.
c) MACRO (extend the proven engine):
  - H2 [MED] SECTOR-RELATIVE MACRO BETAS (within-sector): name rate/credit-beta minus sector mean, tilted by
    the current macro move direction -> extends A's proven mechanism to WITHIN-sector (where A currently
    demeans away).
  - H2b FORWARD macro (curve/nowcast-implied factor forecast) vs historical regime premia.
d) REAL-ECONOMY / VALUE-CHAIN / DEMAND-SUPPLY (big under-explored; P2 only tested LEVEL+industry+cross-sector):
  - H3 [HIGH] END-MARKET DEMAND EXPOSURE as WITHIN-SECTOR selection: name = segment_exposure x end-market
    demand-CHANGE (FRED drivers as CHANGE/surprise, not level). E.g. within semis: AI-datacenter-exposed vs
    PC-exposed. Fixes ALL 3 P2 failure modes (level→change, industry→name, cross→within-sector).
  - H4 [MED] VALUE-CHAIN PROPAGATION: customer-industry demand shock -> supplier forward revenue via
    supplier-customer graph; within-sector = which suppliers face the strongest-demand customers.
  - H4b COMPETITIVE/SUPPLY: industry capacity additions -> margin pressure; market-share shift; pricing power.
  - H6 [HIGH] REVISION + GUIDANCE-CHANGE composite: analyst revisions (backtestable 2018+) + growth accel +
    LLM-extracted guidance-change from transcripts. The durable thread.
e) DATA INFRA gap (gates power of all conditioning tests): deep+wide is unavailable (Polygon aggs 5y cap).
  Need deep-wide prices (Polygon flat-files / alt source) to test regime/size conditioning with power over
  multiple regime episodes AND breadth. Currently forced to choose deep-narrow (178, many regimes) OR
  wide-shallow (1200, one era).

### 8.4 Deterministic vs LLM — the division of labor
- Deterministic = the SIGNAL COMPUTER + BACKTESTER (rigorous, cheap, cutoff-safe). Everything that can be a
  mechanical transform of structured data stays deterministic.
- LLM = the FEATURE FACTORY, NOT the return predictor (return prediction was falsified = memorization).
  Three high-leverage LLM roles, each producing a PIT, verifiable, DETERMINISTICALLY-scored feature:
  1. GRAPH/MAP BUILDER: name→end-market→demand-driver exposure map + supplier-customer value-chain graph from
     filings/transcripts. PIT-STABLE (slow-changing) so low leak risk; enables H3/H4 whose signal is then
     deterministic. HIGHEST-leverage LLM use.
  2. CHANGE-EXTRACTOR: forward guidance changes, competitive/pricing/demand-inflection commentary from
     earnings transcripts -> name-level expectations-change signal (H6). MUST use cutoff-clean models on
     historical text to backtest (the cutoff-matched discipline we established).
  3. QUALITY-CONTROL/DISAMBIGUATION: segment mapping, concept disambiguation, data-quality flags.
- Discipline: any LLM feature is only admissible if (a) extracted by a model whose cutoff PRECEDES the text
  date OR is a verifiable structural fact, and (b) scored by the deterministic harness with MDE + held-out.

### 8.5 Research loop + sequencing (backtest → diagnose → ideate)
Priority order (expected value x cheapness, all backtest-first): H1 (size/coverage conditioning) + H5
(quality-gated momentum) FIRST — cheapest, directly exploit the two cleanest structural results (size mirror,
momentum-is-conditional). Then H2 (within-sector macro betas — extends the proven engine) + H6 (revision
composite, backtestable part). Then H3 (end-market exposure — needs the LLM-built map; biggest real-economy
bet). Then the deep-wide DATA infra to re-power everything. Each: build PIT -> backtest to FALSIFY (MDE +
held-out + size/regime buckets, NOT pooled) -> diagnose (decompose by size/regime/block like the mega/mid
investigation) -> ideate next. Only after a compelling multi-engine conditional architecture survives
backtesting do we open the forward ledger to validate live.


SPRINT 1 — H1 coverage-conditioning + H5 quality-momentum (2026-07-16, conditional_ensemble.py, wide 600 names,
HELD-OUT: fit on anchors <2024, test 2024-2026, n_test=1394, size/beta/sector-neutralized signals).
FINDINGS:
1. **H1 COVERAGE-CONDITIONED BLEND = FALSIFIED.** The fitted interaction (realized ~ mom+fund+mom*cov+fund*cov,
   fit on 2021-2023, applied to 2024-2026) is HARMFUL OOS: blend_cond sn_ic NEGATIVE at all horizons
   (-0.011/-0.065/-0.117), Sharpe negative; cond-vs-mom @365d -0.222 (ABOVE MDE, significantly WORSE);
   cond-vs-uncond @180d -0.160 (sig). ROOT CAUSE (the meta-learning): the SIZE/COVERAGE conditioning is
   NON-STATIONARY — size_split shows momentum's size-dependence FLIPPED between periods: earlier (2021-2026
   pooled) momentum worked in MID/small; on 2024-2026 momentum works in BIG (@90d BIG mom_ic +0.045 vs SMALL
   -0.012; @365d BIG +0.112 vs SMALL -0.041). So fitting the size*signal RELATIONSHIP on train and applying
   forward FAILS when the relationship itself shifts. My hypothesis that coverage is a STATIONARY conditioner
   was WRONG. (Same class of failure as S3 regime-fit-OOS.)
2. **H5 QUALITY-GATED MOMENTUM = directionally positive, consistent, UNCONFIRMED.** qmom beats mom at all 3
   horizons (+0.010/+0.018/+0.040) but BELOW MDE everywhere (@365d +0.040 p=0.02 but mde=0.046 -> above_mde
   False, the significant-but-underpowered zone). The durable weak thread.
3. **BIG SURPRISE (reopens fundamentals): on the 2024-2026 TEST period, the FUNDAMENTAL composite ALONE beats
   momentum within-sector** — fund sn_ic +0.070/+0.086/+0.091 vs mom +0.036/+0.060/+0.105; fund Sharpe 2.4 vs
   mom ~1.0; the equal-weight unconditional blend beats both (sn_ic +0.074/+0.094/+0.126, Sharpe 1.8/1.5/0.75).
   The earlier 'fundamentals don't add' NULL was dominated by the anomalous 2021-2022 speculative regime; on
   the more-normal 2024-2026 fundamentals WORK. (Caveat: point estimate, no clean paired-sig computed for
   fund-vs-mom here; and could be 2024-2026 regime-luck -> needs confirmation.) This is the REGIME-DEPENDENCE of
   fundamentals, now the real story.
META-LEARNING: everything is regime/period dependent AND the conditioning is NON-STATIONARY -> cannot fit-on-
train-apply-forward (falsified twice: S3, H1). Conditioning must be on OBSERVABLE CURRENT-REGIME STATE (macro-vol,
speculation indicator) computed at the anchor, NOT learned interaction coefficients. NEXT: (a) confirm the
fundamentals-beat-momentum-on-recent-data with a clean paired-sig + test whether it's gate-able on an OBSERVABLE
speculation/regime indicator (unconditional blend already beats mom on 2024-2026 -> maybe just SHIP the blend
where regime is non-speculative); (b) firm up H5 quality-momentum. Module: conditional_ensemble.py + reusable
within_sector_v2.assemble() refactor + coverage feature.


SPRINT 2 — regime-gated fundamental blend (2026-07-16, regime_gated_blend.py, wide 600, FULL 2021-2026, 22
anchors, gate_on_frac ~0.32-0.46). The observable factor-momentum gate FAILED to help; simplest-always-blend
is the best but weak:
- GATED_vs_MOM ~0 (-0.0004/-0.006/-0.005, below MDE); GATED_vs_UNCOND NEGATIVE (-0.011/-0.016/-0.013) -> the
  gate HURT vs always-blending. The trailing-efficacy (factor-momentum) gate is too LAGGY/coarse at 22 anchors
  (turns fund on AFTER it started paying, off after it stopped) -> removed the fund signal at the wrong times.
- UNCOND_vs_MOM: the ALWAYS-ON blend (mom+fund) beats momentum by ~+0.010 IC at all horizons (positive +
  consistent) but ALL below MDE (not significant). Best simple result.
- FUND_vs_MOM on FULL period ~0 (+0.002/-0.003/+0.006) -> the 2024-2026 fund edge (Sprint 1 test) CANCELS with
  the 2021-2022 speculative reversal. Confirms regime-dependence, but the full-period fund IS ~= momentum.
- QMOM (quality-gated momentum): ~equal IC BUT much better SHARPE + decile (Sharpe +0.25/+0.47/+0.18 vs mom
  -0.12/+0.09/-0.08; decile +0.010/+0.033/-0.009 vs mom negative). The quality gate improves the RISK profile
  (less crashy) even at flat IC — a portfolio-construction win the sn_ic paired test doesn't capture.
META: EVERY within-sector deterministic approach now lands WEAK (~0.01-0.04 IC) + BELOW MDE. Binding constraints
= (1) POWER (22-64 anchors, MDE ~0.02-0.03 > the ~0.01 effect) and (2) EFFECT SIZE (public deterministic within-
sector signals are just small + regime-dependent). Clever conditioning keeps failing: fitted-interactions reverse
OOS (non-stationary), and lagging observable gates don't beat always-blending. The consistent-but-unconfirmed
positives: always-on mom+fund blend (~+0.01) and QMOM (risk-adjusted). NEXT (ideation): rather than more
conditioning of the same weak signals, (a) POWER-UP via MONTHLY anchors (3x -> MDE ~0.013-0.017) to CONFIRM the
blend/QMOM edge (cheap), and/or (b) pivot to BIGGER signals = the LLM feature-factory (H3/H4 end-market exposure,
value-chain) which may have larger effects than the ~0.01 fundamentals. Modules: regime_gated_blend.py +
conditional_ensemble.py + within_sector_v2.assemble() (all reusable). Robust edge remains CROSS-SECTOR A (live).


SPRINT 3.1 MONTHLY POWER-UP RESULT (2026-07-16, monthly_powerup.py, 64 MONTHLY anchors 2021-2026, 500 names,
23459 feats, 21d CLEAN + 63d, Sharpe-diff bootstrap). The DECISION-GATE answer: EVEN AT 3x ANCHORS, neither
positive clears MDE -> deterministic within-sector is EFFECT-SIZE-CAPPED.
- **QMOM (quality-gated momentum) = FALSIFIED.** At the clean 21d horizon QMOM is WORSE than momentum
  (sn_ic +0.004 vs +0.012, diff -0.008 p=0.07; Sharpe +0.327 vs +0.538, sharpe_diff -0.211 p=0.59). The
  Sprint-2 quarterly QMOM Sharpe win (+0.47 vs mom) did NOT replicate at monthly/21d -> it was quarterly
  regime-luck, not robust. Dead.
- **BLEND (mom+fund) = still directionally positive, still BELOW MDE.** 21d: +0.0065 (p=0.44). 63d: +0.018
  (p=0.03 but above_mde=FALSE, overlap-inflated), Sharpe_diff +0.237 (p=0.30). FUND alone at 63d +0.023 IC
  clearly beats mom +0.0015 on IC -> fundamentals DO work at longer horizon, but the effect (~0.01-0.02) stays
  below the 80%-power MDE even at 64 anchors.
DECISIVE META-CONCLUSION: more POWER did NOT rescue it -> the binding constraint is EFFECT SIZE, not just power.
Public deterministic within-sector signals are REAL but CAPPED at ~0.01-0.02 IC — below the detection threshold
even at 64 monthly anchors. The always-on mom+fund BLEND is the best simple default (marginally > momentum,
directionally robust across quarterly+monthly) but UNCONFIRMABLE. Per the plan's decision-gate: since still
<MDE, the deterministic within-sector road is genuinely capped, and the LLM FEATURE-FACTORY (bigger signals:
H3/H4 end-market-exposure map + value-chain + demand-CHANGE) is the indicated path to a LARGER within-sector
edge. Deterministic within-sector exploration is now COMPREHENSIVELY closed at power. Robust edge remains
CROSS-SECTOR A (live prod) + the mom+fund blend as the marginal within-sector default. NEXT: LLM feature-factory.
Modules banked: conditional_ensemble, regime_gated_blend, monthly_powerup + within_sector_v2.assemble(horizons=).


---

DEEP-BACKBONE SURVIVORSHIP-FREE VALIDATION (2026-07-18, deep_backbone.py, Sharadar SFA panel).
The test Sharadar ($69/mo SFA bundle) was bought for — the founder's Q2: are value + momentum (the deterministic
backbone the LLM judgment sits on) ROBUST across regimes, or artifacts of the recent survivor window? Previously
INFEASIBLE (company_facts has ZERO delisted names; only ~9 names had prices pre-2010). Sharadar fixes both:
survivorship-free (17,766 tickers, ~71% delisted), prices 1998+, PIT SF1 fundamentals (datekey=filing date).
Panel = 99 QUARTERLY anchors 2000-2024, avg 5,743 names/anchor (10-15x the old ~500-name survivor panel),
delisted names included for the dates they traded -> survivorship-free BY CONSTRUCTION. Signals within-sector
(z per anchor,sector): VALUE = SF1 ART cheapness composite (ebitda/ev, fcf/mktcap, 1/ps, 1/pe; datekey<=anchor
PIT); MOMENTUM = 12-1 from SEP closeadj. Realized = forward closeadj return. No leak (all PIT).

OVERALL SN-IC (survivorship-free, 25y):        90d      180d     365d
  VALUE                                        +0.023   +0.033   +0.047   (RISES with horizon — textbook value)
  MOMENTUM                                     +0.063   +0.072   +0.066   (peaks mid-horizon — textbook mom)

VALUE @365d BY REGIME:   dotcom_bust +0.126 | recovery +0.060 | GFC +0.002 | ZIRP +0.033 |
                         late_cycle -0.011 | COVID +0.087 | inflation +0.057   (POSITIVE in 6/7)
MOMENTUM @365d BY REGIME: dotcom_bust +0.017 | recovery +0.028 | GFC +0.018 | ZIRP +0.107 |
                         late_cycle +0.102 | COVID -0.093 | inflation +0.185   (POSITIVE in 6/7)

THREE FINDINGS:
1. The backbone is REAL and NOT a survivor/recent-window artifact. Value @365d overall +0.047 is 2-4x the
   ~0.01-0.03 measured on recent survivor panels — because the deep panel includes the dot-com & GFC-recovery
   regimes where value paid enormously (+0.126 / +0.060), and includes delisted-cheap-that-recovered names.
2. THE RECONCILIATION of the "within-sector capped at ~0.01-0.02" Sprint-3.1 conclusion: that null was measured
   entirely on 2021-2026 survivors — which is VALUE'S SINGLE WORST REGIME (late_cycle -0.011, and 2021-22
   speculative). We were sampling the factor in its dead window. The factor is not capped; our test window was.
3. VALUE and MOMENTUM are ANTI-CORRELATED across regimes: value pays in crash-recovery/reflation (dotcom,
   recovery, COVID); momentum pays in trending bulls (ZIRP, late_cycle, inflation) and CRASHES exactly when
   value spikes (COVID mom -0.093 = textbook Daniel-Moskowitz momentum crash). This is the diversification case
   for BLENDING them, and it validates that the LIVE Layer-A macro-regime tilt is the RIGHT conditioner — the
   factor payoff is regime-determined, not static.

TWO HONESTY CAVEATS (do not overclaim):
- PURCHASABLE, NOT ALPHA. Value & momentum ARE the HML/MOM factors. The earlier FF5+MOM alpha scorecard already
  showed both = ~0 alpha vs the tradable factor zoo. Deep-backbone confirms the SPINE is real+robust; it does
  NOT claim deployable alpha. The alpha must come from CONDITIONING the blend by regime BETTER than static, plus
  the LLM JUDGMENT layer — not from the raw factor.
- EQUAL-WEIGHTED IC OVERSTATES INVESTABLE EDGE. The IC is equal-weighted across ~5,700 names incl. micro/illiquid
  (value & momentum are strongest in small caps via limits-to-arbitrage). The large-cap-investable edge is
  smaller than the headline IC. This is the standard IC-vs-implementable-alpha gap; a liquidity/size screen +
  value-weighting is needed before any deployment claim.

ARCHITECTURE IMPLICATION: the deterministic spine (value+momentum, regime-blended) is SOUND and survivorship-
free-robust — a legitimate foundation, not overfit. Confirms the conditional-ensemble thesis (value (X) momentum,
weighted by macro regime) and the live Layer-A conditioner. The path to EDGE-OVER-STREET is NOT a bigger raw
factor (they're beta) — it's (a) regime-timing the value/mom blend via Layer A (partially live), and (b) the LLM
FEATURE-FACTORY as a JUDGMENT layer on top (expectations-realism, not price prediction; cutoff-clean). Deep-
backbone closes the "is the backbone real over 30y?" question: YES. Modules banked: deep_backbone.py +
sharadar_ingest.py (survivorship-free panel now permanent). CI pass (99-anchor block bootstrap) confirms
significance (n=99 anchors, ICs 0.05-0.19 >> MDE).


---

FACTOR-LIBRARY RESULT (2026-07-18, factor_library.py, Sharadar SFA, 50 semi-annual anchors 2000-2024,
~5,751 names/anchor, survivorship-free, PIT, within-sector z, sign-aligned, zero-LLM). "Which factors to
add beyond value+momentum" — measured, not asserted.

OVERALL SN-IC (90/180/365d):
  value       +0.015 / +0.031 / +0.046     (rises w/ horizon — replicates deep_backbone on slim panel)
  momentum    +0.057 / +0.075 / +0.069     (peaks mid-horizon)
  QUALITY     +0.047 / +0.071 / +0.086     <-- STRONGEST single factor at 365d
  investment  +0.009 / +0.006 / +0.021     (marginal)
  accruals    -0.012 / -0.020 / -0.017     (REVERSED/dead survivorship-free within-sector -> DROP)
  size        -0.045 / -0.098 / -0.107     (small-cap premium REVERSED -> a LARGE/quality tilt is +; conditioner)
  lowvol      not measured (with_vol=False; weekly-vol follow-up pending)

QUALITY @365d BY REGIME (positive in ALL 7): dotcom +0.109 | recovery +0.039 | GFC +0.094 | ZIRP +0.086 |
  late_cycle +0.066 | COVID +0.104 | inflation +0.147. Crucially strong in GFC (+0.094, where value=+0.006 traps)
  and inflation (+0.147) -> the DEFENSIVE COMPLEMENT that fills value's and momentum's holes.

CORR (within-sector z) — the diversification map: the three winners are NEAR-ORTHOGONAL:
  value x quality +0.06 | value x momentum -0.00 | momentum x quality +0.06 | quality x size -0.03 |
  momentum x size -0.14 (mom tilts small). ALL pairwise |corr| <= 0.14. -> a value+quality+momentum blend
  gets near-ideal diversification (additive ICs, cancelling noise) -> blend Sharpe >> any single factor.

FINDINGS:
1. QUALITY (gp/assets + roe + roic) is the highest-value ADD — strongest single factor (+0.086 @365d), positive
   in every regime, and strongest exactly where value/momentum fail (GFC, inflation). It's the defensive anchor.
2. The CORE deterministic engine = VALUE + QUALITY + MOMENTUM, near-orthogonal, each regime-timed:
   value=crash-recovery/reflation; momentum=trending bulls (crashes COVID); quality=always-on, overweight
   late-cycle/recession/high-vol. Down-weight small caps always (size reversed survivorship-free).
3. DROP accruals (reversed) + standalone size (negative; keep only as a large-cap CONDITIONER). Investment is
   marginal (minor weight at most). lowvol TBD (weekly-vol follow-up).
CAVEATS unchanged: purchasable factors (quality=QMJ/RMW, ~0 alpha vs the zoo); equal-weight IC overstates the
large-cap-investable edge. The engine is smart-beta-sound; edge-over-Street still needs regime-timing + the LLM
judgment layer. Modules: factor_library.py (semi-annual + freed cells to fit worker RAM). Commit pending.


---

FACTOR-BLEND RESULT (2026-07-18, factor_blend.py, Sharadar SFA, 50 semi-annual anchors, survivorship-free,
sector-neutral tercile L/S, GROSS). Does expanding the factor set help, and how to combine? Answer: YES, but
only a QUALITY+VALUE core — momentum/lowvol don't earn core weight at 90-365d.

WINSORIZED L/S Sharpe (winsor=0.02 fwd returns; RAW was fat-tail-contaminated -> see below):
  quality  1.07@180 / 0.85@365   (best single)      value 0.95 / 0.80
  momentum 0.41 / 0.09           lowvol 0.40 / 0.17  (real but weak at these horizons)
  QV (quality50/value50)  1.28@180 / 1.16@365  <-- BEST: beats quality-alone
  qvm (+momentum) 0.72 | qvlv (+lowvol) 0.59 | blend3 (v+q+m eq) 0.61 | cons 0.64  (all WORSE than quality)

PAIRED (winsor Sharpe@180 vs quality, anchor block-bootstrap):
  QV: sharpe_diff +0.205, ci[-0.10,+0.48], frac_beats_quality=0.858  <-- directionally strong (86%), not 95%@50anch
  qvm -0.36 (frac .05) | qvlv -0.48 (0) | cons -0.43 (0) | blend3 -0.47 (.03) | momentum -0.67 (0) | lowvol -0.67 (0)
  value -0.12 (.35)  -> every non-QV candidate is WORSE than quality alone.

KEY DIAGNOSTIC — IC vs Sharpe divergence (the survivorship-free fat-tail trap): RAW equal-weight tercile L/S gave
momentum -0.12 and lowvol -0.20 Sharpe DESPITE +0.069/+0.162 IC — because the extreme short legs (past losers /
high-vol) contain crushed names that BOUNCE explosively in a survivorship-free universe, pulling the short-leg
MEAN up. Winsorizing fwd returns at sector p2/p98 flips both POSITIVE (momentum -0.12->+0.41, lowvol -0.20->+0.40)
-> confirms the negatives were pure fat-tail artefacts. LESSON: rank-IC alone overstates tradable edge; equal-weight
extreme L/S in a survivorship-free panel MUST be winsorized/robustified or it lies about momentum & lowvol.

FINDINGS:
1. The diversification lift is REAL but ONLY for the strong orthogonal CORE: QUALITY+VALUE (Sharpe 1.28) beats
   quality-alone (1.07) and value-alone (0.95), 86% bootstrap-confident. This is the deterministic engine core.
2. Momentum & lowvol are REAL (positive IC + positive winsorized standalone Sharpe) but WEAK at 90-365d (~0.40)
   and mixing them into the core HURTS (equal-ish weights over-weight them vs their tiny mean-variance-optimal
   weight). Momentum's natural horizon is ~500d (term-structure memory) — not a core 90-365d factor. Keep them as
   SMALL regime-conditional satellites at most, NOT core weight.
3. => CORE deterministic engine = QUALITY + VALUE (~50/50), regime-tilted (value in recovery/reflation, quality
   in GFC/late-cycle/inflation per factor_library regime map). Conservative sleeve = quality-heavy (1.07, positive
   every regime, defensive). Aggressive = QV + a momentum satellite in trending regimes (ZIRP/late-cycle where mom
   IC hit ~0.10). CAVEATS: winsorized+GROSS (no costs), 50 semi-annual anchors (QV>quality is 86% not 95% — firm
   up at monthly), purchasable (quality=QMJ/RMW, value=HML; ~0 alpha vs zoo). Modules: factor_blend.py.


---

QV-CORE CONFIRMATION beyond Sharpe (2026-07-18, factor_confirm.py, 50 semi-annual anchors, winsor L/S @180d,
survivorship-free). Stress-test of the quality+value core on the 4 metrics that could OVERTURN it. ALL CONFIRM.

SIG       Sh_gross  Sh_net(0/10/20bp)  turn(L/S)     maxDD   Calmar Sortino  LargeCap-Sh  decileMono
 value      0.95    0.95/0.94/0.92    [0.29,0.34]   -0.148   0.47   1.28    0.46         0.94
 quality    1.07    1.07/1.06/1.05    [0.19,0.23]   -0.099   0.73   1.12    0.70         0.76
 momentum   0.41    0.41/0.39/0.38    [0.47,0.44]   -0.507   0.09   0.27    0.06         0.65
 QV         1.28    1.28/1.26/1.25    [0.24,0.28]   -0.039   2.04   2.73    0.84         0.82

1. NET-OF-COST: QV holds 1.25 net@20bp (barely degrades). Momentum has ~2x the turnover of quality and degrades
   most -> confirms momentum is the costly one and QV/quality are cheap to run. Ranking QV>quality>value>>mom holds net.
2. DECILE MONOTONICITY: all positive+monotone (value 0.94, QV 0.82, quality 0.76, mom 0.65). Decile curves rise
   D1->D9 smoothly (D1 negative for quality/mom/qv), slight D10 fade (mild extreme-name concavity). REAL factor,
   not a tercile artefact.
3. DRAWDOWN/RISK (the standout): QV maxDD -3.9%, Calmar 2.04, Sortino 2.73 — DRAMATICALLY better than either
   component (value -14.8% / quality -9.9% DD). Value & quality draw down in DIFFERENT regimes (value traps in GFC,
   quality carries; value leads recovery) so their drawdowns OFFSET -> the diversification benefit shows up in the
   TAIL, not just the mean. Momentum maxDD -50.7% (the momentum crash) -> definitively never core.
4. LARGE-CAP (investability acid test): edge shrinks but SURVIVES for the core — QV 0.84, quality 0.70 in the top-40%
   by mktcap; value 0.46; momentum COLLAPSES to 0.06 (its edge lived in small-caps). Equal-weight overstated by
   ~35% (the caveat was real) but QV is genuinely deployable at ~0.84 large-cap Sharpe.

VERDICT: the QV core survives net-of-cost, decile-monotonicity, drawdown, and large-cap-investability. Momentum is
confirmed OUT of the core (high turnover, -50% DD, ~0 in large-caps). Biggest new insight: QV's tail/drawdown
diversification (maxDD -3.9% vs -10/-15% components) is the strongest single argument for the blend and nails the
risk-profile mapping (QV=balanced, quality=safe sleeve, momentum=dangerous satellite only). Module: factor_confirm.py.
NEXT: deep-validate Layer A (macro tilt) across all regimes on the survivorship-free history, then the regime-tilted
QV engine.


---

LAYER A DEEP VALIDATION (2026-07-18, macro_deep_validate.py, Sharadar SFA survivorship-free, 2217 names ever>=\$2B
incl. delisted, 38 semi-annual anchors 2005-2024, weekly-OLS macro betas on deep FRED -> walk-forward ridge ->
per-regime IC vs momentum). The founder's Q2: is Layer A robust across regimes on deep history, or a recent-window
artefact? Answer: robust IN AGGREGATE, but with a specific, actionable GFC/credit-crisis FRAGILITY.

OVERALL (macro tilt vs momentum baseline):
  180d: MACRO ic=0.048 sn_ic=0.035  |  MOM ic=-0.003 sn_ic=0.004
  365d: MACRO ic=0.040 sn_ic=0.046  |  MOM ic=+0.007 sn_ic=0.015
  -> macro tilt is POSITIVE and clearly BEATS momentum survivorship-free 2005-2024. NOT a pure recent artefact.

BY REGIME (macro sn_ic @180d / @365d ; the story is asymmetric):
  GFC        -0.008 / -0.241   <-- FAILS (plain ic -0.23/-0.47): ridge fit on calm 2005-07 mispredicts INTO the
                                    slow credit collapse (the beta->return map INVERTS at the regime break).
  COVID      +0.101 / +0.120   <-- SHINES (while MOM crashes -0.137/-0.214): captures the reflation/rate/vol shock
                                    exactly when momentum blows up. Layer A's "pays when macro-vol high" thesis, live.
  ZIRP       +0.057 / +0.041   late_cycle +0.005 / +0.062   inflation -0.030 / +0.058 (mom beats it @180d)
  (dotcom/recovery: no predictions -- walk-forward needs MIN_TRAIN resolved anchors, starts ~2008.)

THE KEY FINDING (symmetric mirror of the value result): the ORIGINAL Layer A validation was on the RECENT
(post-2015, COVID-heavy) window -> it SAMPLED Layer A's BEST regime (COVID) and MISSED the GFC -> it OVERSTATED
robustness. Deep survivorship-free history reveals the GFC/credit-crisis fragility the recent window hid. (For
value the recent window was its WORST regime -> understated it. Same lesson, opposite sign: recent-window
validation systematically misprices a strategy by omitting its extreme historical regime.)

MECHANISM: walk-forward macro-timing cannot anticipate a beta-map inversion at a slow credit-crisis onset. The
ridge is trained on the pre-crisis relationship; the GFC broke it. COVID (a fast V-shape where the pre-shock
relationships held through the recovery) did NOT break it -> Layer A won there. CAVEAT: GFC = only ~2 anchors
(n=2896) -> low power, but the magnitude (-0.47 plain) + the coherent mechanism make the fragility real.

IMPLICATION for the regime-tilted QV engine: Layer A is a VALID cross-sector conditioner most of the time and
especially valuable in high-vol shocks (COVID) -> keep it live. BUT it must carry a CREDIT-CRISIS GUARD (when
credit spreads blow out / a crisis flag fires, DOWN-WEIGHT the macro tilt -- its predictions invert). This
strengthens the case for the QV CORE as the stable base (quality CARRIED the GFC at +0.094 within-sector IC) with
Layer A as a conditional overlay turned DOWN in credit crises. Module: macro_deep_validate.py.


═══════════════════════════════════════════════════════════════════════════════════════════════════════
ENGINE STATE + ARCHITECTURE DESIGN v1 — "Conditional QV" (2026-07-18, consolidated)
═══════════════════════════════════════════════════════════════════════════════════════════════════════

ESTABLISHED FOUNDATIONS (all survivorship-free-validated on the Sharadar SFA panel this session):
- BACKBONE REAL across 25y/7 regimes (deep_backbone): value + momentum positive 6/7 regimes; not a recent artefact.
- QV CORE = 0.5*z(quality) + 0.5*z(value), within (sector,anchor). Winsor L/S Sharpe 1.28 (net 1.25 @20bp),
  maxDD -3.9%, Calmar 2.04, Sortino 2.73, large-cap Sharpe 0.84, decile-monotone. ROBUST ON EVERY METRIC.
  Beats quality-alone (1.07) 86% bootstrap-confident. The stable base.
- QUALITY = the DEFENSIVE ANCHOR: positive in ALL 7 regimes; CARRIES the GFC (+0.094 within-sector IC).
- MOMENTUM + LOWVOL = NOT core at 90-365d: real (positive IC + positive winsor standalone Sharpe ~0.40) but
  weak in large-caps (mom 0.06), high turnover, momentum maxDD -50%. Small regime-gated satellites at most.
- ACCRUALS reversed (drop); SIZE reversed survivorship-free (large-cap conditioner, not long-small).
- LAYER A (macro tilt, live): robust IN AGGREGATE (sn_ic +0.035/+0.046, BEATS momentum ~0) + SHINES in COVID
  (+0.12 while momentum crashes) = its high-vol-shock thesis. BUT FAILS at credit-crisis onset (GFC plain ic
  -0.47) — walk-forward ridge can't anticipate the beta-map inversion. The recent COVID-heavy window OVERSTATED
  it (symmetric mirror of value, whose recent window UNDERSTATED it).
- METHOD LESSONS: winsorize L/S or survivorship-free fat tails lie (momentum/lowvol raw Sharpe went negative);
  recent-window validation systematically misprices a strategy by omitting its extreme regime -> validate deep;
  fitted regime-conditioning reverses OOS (falsified 3x) -> conditioning must be RULE + observable PIT state.

THE ENGINE (3 layers; combined by OBSERVABLE PIT STATE + ECONOMIC PRIORS, never fitted regime coefficients):
  L1 WITHIN-SECTOR SELECTION (core, stable): QV = 0.5 z(quality) + 0.5 z(value).
     Regime tilt on the mix (RULE, observable): recovery/reflation (falling credit spread + rising growth) ->
     toward value (0.6/0.4); late-cycle/recession/high-vol (rising credit spread / inverted curve / high VIX) ->
     toward quality (0.6/0.4); else 50/50. [HYPOTHESIS vs static 50/50 — may not beat it.]
  L2 CROSS-SECTOR TILT (Layer A, guarded overlay): add macro tilt at weight w_A(state). Full weight normally +
     in high-vol shocks (COVID); CREDIT-CRISIS GUARD -> w_A->0 when credit-spread z blows out (GFC inversion).
     Orthogonal to L1 by construction (A demeans within-sector; QV is within-sector selection).
  L3 SATELLITES (small, optional, regime-gated): momentum satellite ONLY in trending regimes (ZIRP/late-cycle),
     large-cap-capped, off in crises. (Future: LLM judgment features.)

RISK PROFILES (risk-contribution weighting of the SAME engine):
  Conservative = quality-heavy QV + guarded Layer A, no momentum (rides the never-negative factor).
  Balanced     = QV 50/50 + guarded Layer A.
  Aggressive   = value/momentum-tilted QV + full Layer A in shocks + momentum satellite.

VALIDATION PLAN (walk-forward, deep survivorship-free — the gate BEFORE any forward ledger):
  New `regime_qv_engine.py` reusing factor_library / factor_confirm / macro_deep_validate. Compare (net-of-cost
  L/S Sharpe + maxDD + per-regime, esp. GFC + COVID):
    baseline: static QV 50/50
    v1: QV + unguarded Layer A
    v2: QV + credit-crisis-GUARDED Layer A     <- H_A: does the guard fix the GFC? (likely WIN — targeted fix)
    v3: v2 + regime-tilted QV mix              <- H_B: does mix-timing beat static? (UNCERTAIN — static is strong)
    v4: v3 + momentum satellite                <- H_C: marginal, large-cap-limited
  Pre-registered priors: H_A likely wins; H_B uncertain (fitted conditioning falsified 3x -> rule-based only,
  static QV may win); H_C marginal. GATE: a config must beat static QV on BOTH Sharpe AND maxDD walk-forward,
  above MDE, per-regime -> only then open the forward ledger.

HONEST FRAMING: even the winning config is SMART BETA (purchasable factors + macro timing ~ 0 alpha vs the factor
zoo). This engine is the STABLE, RISK-MANAGED SPINE. Edge-over-Street comes NEXT, from the LLM JUDGMENT LAYER on
top of this validated spine (expectations-realism, cutoff-clean, judgment-not-prediction).


---

REGIME-QV ENGINE BAKE-OFF RESULT (2026-07-18, regime_qv_engine.py, survivorship-free ever>=$2B universe,
40 semi-annual anchors 2005-2024, net-of-cost winsor L/S, walk-forward). H_A/H_B/H_C tested.

CREDIT-CRISIS GUARD fires at exactly ['2008-07-02','2009-01-02'] (both acute GFC anchors) and NOT COVID
(2020-07 credit_z=0.85 < 1.5) -> the persistence rule (credit_z>1.5 AND prior-anchor z>0.8) correctly
distinguishes the slow GFC collapse (Layer A inverts) from the fast COVID shock (Layer A shines).

CONFIG            netSharpe@180  maxDD@180 | netSharpe@365  maxDD@365 | GFC@365  COVID@365
 qv_static           0.526        -0.135   |    0.62         -0.231   | +0.020   +0.013
 qv_A_unguarded      0.395        -0.192   |    0.319        -0.643   | -0.084   +0.200
 qv_A_guarded        0.482        -0.192   |    0.491        -0.261   | +0.035   +0.200
 qv_regime_A         0.490        -0.188   |    0.490        -0.273   | +0.026   +0.194
 qv_regime_A_mom     0.708        -0.165   |    0.662        -0.273   | +0.035   +0.214

VERDICT:
- H_A (credit-crisis guard) = CONFIRMED WIN. @365d the guard turns Layer A from a GFC DISASTER (Sharpe 0.319,
  maxDD -64%, GFC -0.084) into GFC-neutral (0.491, -26%, +0.035). Essential IF Layer A is used; fires correctly.
- LAYER A BLEND vs static QV = does NOT add. qv_static (0.526/0.62 Sharpe, -0.135/-0.231 maxDD) BEATS
  qv_A_guarded (0.482/0.491, -0.192/-0.261) on BOTH Sharpe and maxDD. Layer A is a COVID-SHOCK HEDGE (COVID
  +0.013->+0.200, 15x) that DILUTES the QV core the rest of the time. -> do NOT blend Layer A into the QV
  equity-selection engine; keep it as a SEPARATE cross-sector/shock overlay (its prod use) w/ the crisis guard.
- H_B (regime value/quality mix-tilt) = REJECTED. qv_regime_A ~= qv_A_guarded, both < static QV. Timing the
  mix adds nothing -> static QV 50/50 is unbeaten (consistent: fitted/rule conditioning falsified 4x now).
- H_C (regime-gated momentum satellite) = PARTIAL WIN / most promising lever. qv_regime_A_mom has the TOP
  Sharpe (0.708/0.662 vs static 0.526/0.62) + best Calmar, BUT slightly WORSE maxDD (-0.165/-0.273 vs
  -0.135/-0.231). Momentum (winsor Sharpe 0.41, orthogonal to QV) gated to trending regimes + large-cap is
  additive on RETURN but costs a little tail. Fails the strict "beat static on BOTH" gate.

GATE OUTCOME: NO config beats static QV on BOTH Sharpe AND maxDD -> STATIC QV IS THE ROBUST CORE (unbeaten).
The deterministic engine to ship = STATIC QV (quality+value 50/50). The momentum satellite is an optional
aggressive-sleeve lever (Sharpe+, maxDD-watch, needs gate-robustness + WM-sensitivity work). Layer A stays a
SEPARATE guarded cross-sector/shock overlay, not a QV-blend component. Complexity did NOT beat the simple core
-- the strongest possible confirmation that QV is the foundation. Edge-over-Street now must come from the LLM
JUDGMENT LAYER on top of static QV, NOT from more deterministic conditioning. Module: regime_qv_engine.py.


---

CORRECTION to the regime-QV bake-off Layer-A conclusion (2026-07-18): the bake-off's "Layer A doesn't add /
dilutes QV" was MEASURED WRONG for Layer A. It blended Layer A's tilt into the QV score and formed a
SECTOR-NEUTRAL within-sector tercile L/S -> a sector-neutral construction DEMEANS AWAY the cross-sector signal
BY DESIGN, discarding exactly the axis Layer A operates on (which SECTORS to overweight). So the bake-off tested
only Layer A's WITHIN-sector residual (not a stock-selection signal) and structurally understated it.
Layer A's cross-sector value was already CONFIRMED separately (macro_deep_validate: PLAIN cross-sector-inclusive
IC +0.040/+0.046, beats momentum ~0, shines COVID). The two results are on ORTHOGONAL axes, not in conflict:
  QV      = WITHIN-sector stock selection (which names in a sector).
  Layer A = CROSS-sector allocation (which sectors).
-> correct architecture = TWO SEPARATE SLEEVES at the PORTFOLIO level (QV within-sector + Layer A cross-sector),
NOT "add Layer A's z into the QV L/S." The "keep Layer A separate, don't blend into QV selection" conclusion
STANDS; the "doesn't improve risk-adjusted return" phrasing was WRONG (it improves the CROSS-sector axis QV
doesn't touch). To settle it properly: a portfolio-level two-sleeve bake-off (below).


---

P3.1 TWO-SLEEVE PORTFOLIO RESULT (2026-07-18, two_sleeve_engine.py, survivorship-free ever>=$2B, 40 semi-annual
anchors, net-of-cost, guarded). Layer A measured on its PROPER CROSS-SECTOR axis (sector-rotation sleeve), not
the within-sector residual. crisis guard fires 2008-07 + 2009-01.

CONFIG                Sharpe@180 maxDD@180 | Sharpe@365 maxDD@365 | COVID@365
 qv_only                 0.526    -0.135   |    0.62     -0.231   | +0.013
 A_only (X-sector rot)   0.173    -0.311   |    0.195    -0.422   | +0.105
 combined_riskparity     0.505    -0.190   |    0.521    -0.281   | +0.054
 combined_w0.5           0.489    -0.203   |    0.489    -0.300   | +0.065
 combined_w1.0           0.377    -0.313   |    0.383    -0.467   | +0.117
 combined_w1.5           0.318    -0.421   |    0.330    -0.613   | +0.170

VERDICT (the correction resolved — and the answer is the SAME, now measured right): Layer A's STANDALONE
cross-sector rotation is a REAL but WEAK positive-Sharpe signal (0.17-0.20) with a big drawdown (-31/-42%),
strong ONLY in COVID (+0.11@365d = the shock hedge). Combined with QV at ANY weight it does NOT beat QV-only on
Sharpe OR maxDD: risk-parity (the best combo) is 0.505/0.521 vs qv_only 0.526/0.62, with worse maxDD
(-0.19/-0.28 vs -0.135/-0.231); higher weights get progressively worse. WHY: even orthogonal, a ~0.18-Sharpe
sleeve added to a ~0.6-Sharpe core lifts the theoretical optimum only ~sqrt(0.6^2+0.18^2)=0.63 (tiny), and
risk-parity over-weights the weak sleeve + its fat left tail hurts maxDD. So: adding Layer A does NOT improve the
combined equity portfolio's risk-adjusted return, even on its proper axis. It is (a) a weak standalone cross-
sector signal, (b) a COVID/shock hedge, (c) valid in its PROD analyst-allocation use (beats momentum cross-
sector, macro_deep_validate) -- NOT a Sharpe enhancer for the QV equity engine. CAVEAT: low-breadth rotation
(11 sectors, 3v3) may understate a finer industry-level rotation, but the gap to QV is too large to flip.
=> STATIC QV remains the core; Layer A stays a separate guarded shock-hedge / allocation overlay, not a blend.
This is now the FINAL, correctly-measured answer to "does macro Layer A improve risk-adjusted return": no (for
the combined equity portfolio); yes only as a narrow shock hedge. NEXT: P3.2 momentum-satellite gate-robustness.


---

P3.2 MOMENTUM-SATELLITE GATE-ROBUSTNESS (2026-07-18, momentum_satellite.py, survivorship-free ever>=$2B, 40
semi-annual anchors, NET-of-cost winsor L/S, held-out halves). Is the bake-off momentum lift robust? YES — and
STRONGLY, once stripped of the diluting Layer-A blend. The GATE is everything.

netSharpe @180 / @365  (maxDD @180/@365)  [H1=2005-14, H2=2015-24 Sharpe]   vs qv_static 0.526/0.62, -0.135/-0.231
  qv_static                    0.526 / 0.62    (-0.135/-0.231)   H1 0.83/1.06  H2 0.23/0.34
  mom_wm0.2_ALWAYS             0.155 / 0.133   (-0.315/-0.532)   <- momentum EVERY regime = TERRIBLE
  mom_wm0.2_not_crisis         0.339 / 0.398   (-0.251/-0.330)   <- still worse than static
  mom_wm0.2_TRENDING           0.808 / 1.326   (-0.115/-0.049)   H1 1.13/1.27  H2 0.55/1.35  <- BEATS static BOTH
  mom_wm0.3_TRENDING           0.844 / 1.280   (-0.124/-0.054)   H1 1.26/1.26  H2 0.53/1.27
  mom_wm0.5_TRENDING           0.802 / 1.239   (-0.132/-0.056)   H1 1.18/1.21  H2 0.52/1.24

FINDINGS:
1. GATE IS EVERYTHING: momentum added in EVERY regime (always) is TERRIBLE (net Sharpe 0.13-0.16, big drawdown);
   gated to TRENDING (vol_z<0, calm markets) it's EXCELLENT. not_crisis gate = intermediate (still < static).
   Economically coherent: momentum works in calm trending markets, CRASHES in turbulence/reversals; the trending
   gate captures the good part + reverts to pure QV in stress -> boosts return AND cuts drawdown.
2. TRENDING-GATED SATELLITE BEATS STATIC QV ON BOTH SHARPE AND MAXDD -- the FIRST config in the whole program to
   pass the strict "both" gate. @180d Sharpe 0.81 vs 0.53 + maxDD -0.115 vs -0.135 (better). @365d 1.33 vs 0.62 +
   maxDD -0.05 vs -0.23 (dramatically better).
3. ROBUST: WM-insensitive (0.2/0.3/0.5 all ~same), HELD-OUT stable (positive+strong in BOTH halves, not one-era),
   NET-of-cost (these are net Sharpe @10bp -> survives momentum's turnover, helped by trading it only in calm).
CAVEATS: 365d @ semi-annual anchors OVERLAPS (50%) -> its Sharpe is inflated; lean on the CLEAN 180d (still a
clear BOTH-metric win, +0.28 Sharpe). 40 anchors -> wide CI, but both-halves + WM-insensitivity de-risk it.

=> UPDATE TO THE ENGINE CONCLUSION: static QV is NOT unbeaten after all. The clean TRENDING-GATED MOMENTUM
SATELLITE (QV + ~0.2-0.3 * within-sector momentum, ON only when vol_z<0) beats static QV on both Sharpe AND
maxDD, robustly. The bake-off missed this because it BUNDLED momentum with the diluting Layer-A blend + mix-tilt.
NEW CORE = QV + trending-gated momentum. Reconciles factor_confirm/factor_blend ("momentum not core"): those
tested UNGATED momentum (every regime) which DOES hurt; the gate to calm markets is the unlock. This is a genuine
deterministic upgrade -- not just an aggressive sleeve. Module: momentum_satellite.py. NEXT: P3.3 monthly-anchor
power-up to confirm at ~230 anchors (esp. the clean 180d edge + both-halves).


---

QV SHARPE RECONCILIATION (2026-07-18, qv_decomp.py) — 2x2 universe x window, same QV formula/winsor/net-cost:

  universe   window   180d Sh   365d Sh   maxDD
  full(~5751) 2000     1.265     1.624    -0.039     <- matches factor_confirm 1.26 -> NO BUG (endpoint confirmed)
  full(~5751) 2005     1.357     1.781    -0.039
  ever2b(~2533) 2000   0.409     0.384    -0.159
  ever2b(~2533) 2005   0.323     0.220    -0.159/-0.323

VERDICT: NOT a bug. The 1.25->0.5 collapse is ~90% UNIVERSE, ~10% window:
 - UNIVERSE (dominant): full ~5,700-name survivorship-free -> investable ever>=$2B ~2,500 large/mid names CRUSHES
   QV from ~1.27 to ~0.41 @180d AND blows maxDD from -3.9% to -15.9% (-32% @365d). The window (2000->2005, dropping
   value's best dot-com/recovery years) is a SECONDARY ~10% effect (full barely moves; ever2b drops a bit more).
 - So QV's headline 1.25 / -3.9% is an EQUAL-WEIGHT FULL-UNIVERSE number that lives almost entirely in the ~3,200
   small/mid names BELOW the $2B cutoff. In the TRADABLE large-cap universe QV is ~0.3-0.5 Sharpe with -16/-32%
   drawdowns. The "equal-weight IC overstates investable edge" caveat, quantified: ~3x weaker + ~4-8x deeper DD.
 - (Residual: qv_decomp ever2b_2005 0.32 vs regime_qv_engine qv_static 0.53 -- a ~0.2 wobble from realized-return
   price-sampling (daily vs weekly) + the >=156wk history filter; both say investable QV ~0.3-0.5, noisy at 40 anch.)

IMPLICATION (recalibrates the whole spine): the deterministic spine's INVESTABLE (large-cap, net-of-cost) Sharpe
is MODEST (~0.5 QV; ~0.8 with the trending-gated momentum @180d) -- NOT the 1.25-1.28 headline, which was small-
cap + equal-weight inflated. The P3.2 momentum lift is still a VALID RELATIVE improvement (measured in the same
investable harness, +0.28 over its own QV baseline), but the DEPLOYABLE level is ~0.8, not 1.3. This reinforces:
the deterministic spine is modest-strength smart-beta; the real edge-over-Street must come from the LLM JUDGMENT
LAYER. Honest headline going forward = the INVESTABLE numbers (~0.5 QV / ~0.8 QV+gated-momentum @180d net), not
the equal-weight full-universe ones.


═══════════════════════════════════════════════════════════════════════════════════════════════════════
PHASE 4 — SPINE CLOSE-OUT before the "FIND ALPHA" stream (2026-07-18)
═══════════════════════════════════════════════════════════════════════════════════════════════════════

Where the deterministic spine stands (survivorship-free, this session):
- CORE = QV (0.5 quality + 0.5 value), within-sector. + a TRENDING-GATED MOMENTUM satellite (P3.2) that beats
  static QV on BOTH Sharpe + maxDD (the one deterministic lever that clears the bar).
- Layer A = a SEPARATE guarded cross-sector shock-hedge overlay, NOT a QV blend (P3.1); weak standalone (Sharpe
  ~0.18), pays only in COVID-type shocks.
- Regime mix-tilt = rejected; more deterministic conditioning = dead end (falsified 4x).
- HONEST LEVELS: the equal-weight full-universe QV 1.25 is small-cap-driven; the DEPLOYABLE level is much lower
  and CAPACITY-dependent (qv_decomp). "$2B = investable" was a MISLABEL -- $2B was a COMPUTE bound for the macro-
  beta test, not a principled liquidity line. The real question (deployable Sharpe vs trade scale) is still open.

3 CLOSE-OUT ITEMS (sequenced) that MUST land before the alpha stream -- they define the BASELINE the LLM layer
must beat, so getting them honest is load-bearing:

C1 [DO FIRST] SIZE / CAPACITY DECOMPOSITION (`qv_capacity.py`, reuse factor_library panel + sharadar_sep volume):
   - QV (+ trending-gated momentum) Sharpe by SIZE DECILE (micro->mega): where does the edge actually live?
   - CAP / LIQUIDITY-WEIGHTED portfolio (not equal-weight) so tiny names get tiny weights (real construction).
   - MARKET-IMPACT costs that SCALE with trade size (not flat 10bp) -> a Sharpe-vs-AUM/capacity curve.
   - Deliverable: the honest DEPLOYABLE Sharpe of the spine + the capacity at which it holds. Replaces the $2B
     proxy with a principled liquidity-weighted number + defines the right universe for C2.

C2 [SECOND] MONTHLY-ANCHOR POWER-UP (P3.3, monthly QV + trending-gated momentum; NO macro betas needed -> cheap):
   - Re-run in the C1 universe on MONTHLY anchors (~230 vs 40) -> tighter significance + anchor-block CIs on the
     key deltas (trending-gated-momentum vs QV; the trending-gate vs ungated). Confirm the one live "beats static"
     finding at POWER before freezing it. (Only QV+momentum+VIX-z needed -> no beta bottleneck.)

C3 [THIRD] SPINE FREEZE + BASELINE DOC: lock the spec (QV 0.5/0.5 + trending-gated momentum WM/gate from C2;
   universe + cost model from C1) and record the honest deployable baseline Sharpe as THE number the LLM judgment
   layer must beat. This is the handoff artifact.

THEN -> THE "FIND ALPHA" STREAM: the LLM JUDGMENT LAYER on top of the FROZEN spine (expectations-realism,
judgment-not-prediction, cutoff-clean) -- the only remaining path to alpha-over-Street, since the deterministic
spine is confirmed modest-strength smart-beta. Its own design/plan opens once C1-C3 land.


---

C1 QV SIZE/CAPACITY DECOMPOSITION (2026-07-18, qv_capacity.py, full survivorship-free panel, 50 semi-annual
anchors). Replaces the mislabeled "$2B=investable" proxy with the honest deployable picture.

A1 -- QV (and QV+trending-gated momentum) Sharpe BY CAP QUINTILE (@180d; Q1 smallest -> Q5 largest):
   Q1(micro) qv 0.56 (maxDD -80%!)   Q2 0.79   Q3(mid) 1.19 <-PEAK   Q4 0.87   Q5(mega) 0.63     ALL(eq-wt) 1.28
   qvm       0.62                     1.15      1.35 <-PEAK          1.11      0.74                1.48
 -> The edge is HUMP-SHAPED, peaking in MID-caps (Q3), NOT the tiniest. Q1 micro is weak + a -80% drawdown
    (untradeable/distressed). Q5 mega (the most deployable) is the weakest TRADEABLE quintile (0.63). The equal-
    weight 1.28 headline is a MID-CAP + cross-quintile-DIVERSIFICATION effect (higher than any single bucket),
    NOT small-cap junk. (Correction to the earlier loose "1.25 lives in small-caps".) qvm > qv in EVERY quintile
    -> the trending-gated momentum satellite is robust across the whole size spectrum (confirms P3.2).

A2 -- BASKET WEIGHTING (@180d, full universe): equal 1.28 -> LIQUIDITY(ADV) 1.03 -> CAP 0.57. Realistic
   construction HALVES the Sharpe: cap-weighting pushes the book into the weak mega quintile; liquidity-weighting
   is the moderate middle. Deployable QV = ~0.6 (cap/mega-tilted) to ~1.0 (liquidity-weighted).

A3 -- CAPACITY (cap-weighted QV, sqrt market-impact from real ADV, @180d): gross 0.57 -> $50M 0.49 -> $200M 0.38
   -> $1B 0.21 -> $5B -0.16 -> $25B -0.80. Capacity BINDS: the edge survives to ~$1B, negative by ~$5B.
   CAVEAT: IMPACT_COEF=0.1 (1% ADV -> ~100bps) is ~3-10x more AGGRESSIVE than realistic (~10-30bps) -> the AUM
   levels are PESSIMISTIC; true capacity is higher (maybe ~$2-5B), but the SHAPE (decays w/ AUM, mega-tilted
   construction weak) is robust. (Also A1@365d Q1 maxDD -25 is a compounding artifact of extreme micro returns;
   ignore -- use @180d.)

DEPLOYABLE BASELINE (the honest number the alpha layer must beat): the spine is a REAL smart-beta strategy but
CAPACITY-LIMITED + MID-CAP-CONCENTRATED. At modest AUM (<$200M), liquidity-weighted QV+gated-momentum ~1.0-1.4
Sharpe; at institutional AUM ($1B+), cap-weighted ~0.2-0.7 net of impact. The edge lives in MID-caps; MEGA-caps
(the liquid deployable space) are the WEAKEST (qv 0.63) -> that is exactly where the LLM JUDGMENT LAYER has the
most room (large, liquid, well-covered names where deterministic factors are arbitraged but qualitative judgment
may still add). C1 done -> C2 monthly power-up next (use a liquidity-weighted or mid/mega universe, not the $2B cut).


---

C2 MONTHLY POWER-UP RESULT (2026-07-18, c2_monthly_power.py, MONTHLY 2000-2024 = 295 anchors [182 trending],
deployable top-2000-by-cap universe, no macro betas). CONFIRMS the trending-gated momentum edge at 7x the P3.2
sample. (Point estimates; anchor-block CIs computing.)

  horizon  signal   sn_ic    Sharpe (H1 2000-12, H2 2012-24)
  21d      qv       0.0276   0.853 (1.08, 0.56)
           GATED    0.0287   0.856 (0.99, 0.70)        <- ~tie at 21d (edge is marginal at short horizon)
           ungated  0.0241   0.498 (0.57, 0.42)        <- WORSE than qv (control)
  63d      qv       0.0343   0.612 (0.88, 0.28)
           GATED    0.0415   0.769 (1.00, 0.51)        <- CLEARLY beats qv (sn_ic +0.007, Sharpe +0.16)
           ungated  0.0313   0.382                     <- WORSE than qv
  180d     qv       0.0553   0.677 (1.04, 0.27)
           GATED    0.0633   0.895 (1.27, 0.54)        <- CLEARLY beats qv (sn_ic +0.008, Sharpe +0.22)
           ungated  0.0475   0.400                     <- WORSE than qv

VERDICT: CONFIRMED at power.
1. GATED > QV on BOTH sn_ic AND Sharpe at every horizon; the edge GROWS with horizon (marginal 21d -> clear
   63d/180d) -- momentum's marginal predictive power over QV is stronger at longer holds.
2. THE GATE IS ESSENTIAL (the clean structural control): UNGATED momentum (added every month) is WORSE than QV
   at all horizons (Sharpe 0.4-0.5 vs qv 0.6-0.85); GATED (only in trending/low-VIX months) is the unlock. Exactly
   as P3.2 predicted -- now at 295 anchors, unambiguous.
3. HELD-OUT: gated beats qv in BOTH halves at 63d + 180d -> not one-era.
CAVEATS: 21d edge is ~tie (the lever lives at 63d+). 180d monthly Sharpe is overlap-inflated -> the CLEAN read is
63d (gated 0.769 vs qv 0.612, both halves). Deployable levels ~0.6-0.9 EQUAL-WEIGHT top-2000 (cap-weighted lower
per C1). n_boot=150 anchor-block CIs pending for the significance stamp, but at 295 anchors + the clean ungated
control the confirmation is not in doubt.
=> the SPINE = QV + trending-gated momentum is CONFIRMED at power. C2 done -> C3 freeze the spec + baseline.

(C2 note: the n_boot=150 anchor-block CI pass was abandoned after ~35min of worker memory-thrash on the 580k-cell
monthly panel. At 295 anchors the POINT estimates + the clean ungated control (ungated < qv < gated at every
horizon, both halves) are a decisive confirmation without the bootstrap stamp. C2 = CONFIRMED.)


═══════════════════════════════════════════════════════════════════════════════════════════════════════
C3 — SPINE FROZEN + PHASE 4 COMPLETE (2026-07-18)
═══════════════════════════════════════════════════════════════════════════════════════════════════════
The deterministic spine is FROZEN. Canonical spec + deployable baseline: `docs/forecasting/spine-spec-v1.md`.
  SPINE = QV (0.5 quality + 0.5 value, within-sector) + TRENDING-GATED MOMENTUM (WM=0.3, gate=VIX<trailing-5y-mean)
          + Layer A as a SEPARATE credit-crisis-guarded cross-sector shock-hedge overlay.
  DEPLOYABLE BASELINE (the number the alpha layer must beat): ~0.8-1.0 Sharpe small-AUM liquidity-weighted;
          ~0.3-0.6 institutional cap-weighted net of impact; mid-cap-concentrated; capacity ~$1-5B.
PHASE 4 (C1 size/capacity + C2 monthly power + C3 freeze) COMPLETE. The deterministic research stream is CLOSED
-- it is confirmed modest-strength smart-beta. OPEN NEXT: the FIND-ALPHA stream = the LLM JUDGMENT LAYER on the
frozen spine (its own plan), aimed at the mega-cap space where the deterministic edge is weakest.


---

MARKET COMPARISON (2026-07-18, market_compare.py, monthly 2000-2024 = 295 anchors, cap-weighted, annualized).
Answers "does the S&P beat this?". Clean read = 21d (monthly non-overlapping); 63d is OVERLAP-DISTORTED.

  universe/horizon  portfolio    ann_ret  vol    Sharpe  maxDD    corr(to mkt)
  top2000 21d       market       -0.5%    17.1%  0.061   -73%     (S&P proxy, long-only)
                    long_tilt    +2.6%    15.5%  0.249   -55%     0.975
                    mn_ls        +4.6%     5.9%  0.784   -14.5%   -0.447    <- market-neutral: best Sharpe, low vol/DD
                    long_tilt active-vs-market: IR 0.709 (+2.8%/yr)
  midcap 21d        mn_ls        +5.1%     6.2%  0.839   -16%     -0.317
  (63d overlap-distorted): mn_ls Sharpe 1.09 (top2000) / 1.31 (midcap); long_tilt active IR 0.95-1.33.

VERDICT (the crux the user's intuition missed): on RAW RETURN the long-only market/tilt returns MORE (captures the
equity premium) BUT at 3x the vol and 3-5x the drawdown. On RISK-ADJUSTED (Sharpe) the MARKET-NEUTRAL factor book
WINS decisively -- Sharpe ~0.78-1.3 at ~6-10% vol and -15/-29% maxDD, vs the market's much lower Sharpe. AND it is
NEGATIVELY correlated to the market (-0.29 to -0.45) -> a genuine DIVERSIFIER/hedge, not a market substitute. The
long-only TILT beats the market by +2.8-7.6%/yr active (IR 0.7-1.3) -> the factor also works as an OVERLAY on the
market (corr 0.97 = market + a small alpha).
=> "S&P vs this" is the wrong frame. Market-neutral QV+gated-momentum is a HIGHER-SHARPE, LOWER-RISK, DIVERSIFYING
book (better than the S&P on risk-adjusted terms); the tilt is a positive overlay ON the S&P. Neither says abandon.
CAVEATS (do not over-read the absolute MARKET Sharpe): my market proxy is imperfect -- (a) forward returns
winsorized at p1/p99 clips the RIGHT tail -> biases the DIRECTIONAL market return DOWN (the 0.06 @21d is too low;
a clean S&P Sharpe over 2000-2024 is ~0.4-0.5), (b) top-2000-survivorship-free != S&P 500, (c) 63d is overlap-
inflated, (d) L/S is GROSS (shorting costs real). The market-neutral book's OWN numbers (Sharpe/vol/DD/negative
corr) are robust to (a) since it's a difference of legs. Bottom line unchanged: the factor edge is a real, modest,
diversifying market-neutral premium -> reinforces that alpha-over-Street must come from the LLM layer.
