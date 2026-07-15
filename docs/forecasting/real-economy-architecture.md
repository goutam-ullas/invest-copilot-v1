# Real-Economy Multi-Signal Forecasting Architecture (design v1, 2026-07-15)

## 0. Why a new design (what the evidence forces)

Everything we've tested memorization-free has failed, and the inventory showed why:
**almost every "architecture" we built is the same signal — an LLM reasoning over
fundamentals + Street — recombined with calibration layers.** Cutoff-matched, that
signal has no edge (the LLM's apparent skill was memorization of famous names'
outcomes). The only genuinely independent signals we have are **momentum**
(mechanical, modest, honest) and **structured real-economy data** (built, never
tested). You cannot get an ensemble edge by re-weighting one correlated signal.

So the design is built around four hard constraints the evidence imposes:

1. **Signal independence is the product.** Edge must come from *combining
   uncorrelated signals*, not from a cleverer prompt over the same fundamentals.
2. **The LLM is an integrator/judge, not a calculator or an oracle.** LLMs are
   unreliable at arithmetic and memorize outcomes; they are good at integrating
   messy qualitative information and weighting signals by context. Deterministic
   tools do the math; the LLM does judgment it can't fake.
3. **Every LLM contribution is measured against a deterministic baseline,
   memorization-free.** An LLM layer ships only if it beats the no-LLM baseline on
   cutoff-matched data (ablation). This is non-negotiable given what we found.
4. **PIT everywhere, leak-audited.** Every feature is as-of-anchor and passes the
   `leak_audit` "does it change with as_of?" probe. No exceptions (we were burned
   twice).

## 1. First principles: what actually moves a 3–12 month stock price

Decompose expected forward return into components with *known, weak,
regime-dependent* predictability (the honest finance base rates):

| Component | Predictive signal (PIT) | Independence |
|---|---|---|
| **Cash-flow surprise vs expectations** | earnings-revision momentum, guidance trajectory, beat/miss history, **forward end-market demand** | demand is the orthogonal one |
| **Discount-rate / risk-premium shifts** | macro regime (rates, credit, curve), factor rotation, sector cycle | independent, macro-driven |
| **Positioning / sentiment / flow** | price momentum, short interest, insider, options skew | independent, mechanical |
| **Valuation mean-reversion** | value/quality extremes, **factor-conditioned** reversion (not global) | semi-independent |
| **Idiosyncratic catalysts** | product cycles, regulation, M&A, capacity | qualitative, LLM-suited |

The predictable slice is small; the architecture's job is to **assemble each
component as an independent PIT feature and integrate them with regime awareness.**
Momentum already captures the third row — so the *net-new* value must come from the
demand/expectations and regime/catalyst rows, which is exactly where an LLM +
real-economy data can contribute over a pure factor model.

## 2. Architecture — five layers

```
 ┌─ L1  Deterministic signal substrate (independent PIT feature streams) ───────┐
 │   technicals · fundamentals/quality/value · revisions · real-economy demand │
 │   · macro regime · positioning        (each a normalized, leak-audited z)    │
 └───────────────┬──────────────────────────────────────────────┬─────────────┘
                 ▼                                                ▼
 ┌─ L2  Deterministic BASE forecaster ──────────┐   ┌─ L3  LLM analyst pod ─────────────┐
 │  regularized combine of L1 → base return      │   │  specialized analysts, PIT + tools │
 │  distribution per horizon. THE BASELINE the   │   │  Demand · Fundamental · Technical  │
 │  LLM must beat. Zero LLM. (≈ factor model)    │   │  Catalyst · Skeptic → PM synthesis │
 └───────────────┬──────────────────────────────┘   └───────────────┬───────────────────┘
                 │                                                    │ bounded tilt +
                 └───────────────────┬────────────────────────────────┘ scenario view
                                     ▼
 ┌─ L4  Deterministic pricing + calibration ───────────────────────────────────┐
 │  base ⊕ bounded LLM tilt → scenario mixture → calibrated p10/p50/p90         │
 │  (reuse the A/B width + SN-repair overlays; width from realized dispersion)  │
 └───────────────┬──────────────────────────────────────────────────────────────┘
                 ▼
 ┌─ L5  Evaluation (cutoff-matched, full metric suite, ablation) ───────────────┐
 │  L2-only vs L2+each-analyst vs momentum vs consensus — memorization-free      │
 │  significance-gated. An analyst ships only if it adds measurable lift.        │
 └──────────────────────────────────────────────────────────────────────────────┘
```

### L1 — Deterministic signal substrate (independent feature streams)
Each stream is a mechanical, PIT, leak-audited feature (cross-sectionally z-scored):
- **Technical/flow:** 12-1 momentum, 3/6/12m trend, volatility, mean-reversion, (short interest, insider, options skew where available).
- **Fundamental:** value (FCF yield, EV/EBITDA, P/B), quality (ROIC, margin trend, Piotroski, accruals), growth (rev/EPS trajectory) — from `pit_fundamentals` + `company_facts`.
- **Revisions/expectations:** consensus estimate momentum (90d), beat/miss streak, guidance credibility — PIT from `consensus_estimates` / `earnings_actuals`.
- **Real-economy demand (the independent lever):** forward end-market demand, value-chain win/lose position, industry cycle stage, macro exposure — from the **real-economy-depth program** (FRED substrate, `industry_outlook`, `value_chain_winners_losers`, `get_forward_demand`), made strictly PIT.
- **Macro regime:** rates/credit/curve state, sector-cycle stage — regime tags that *condition* the other signals.

### L2 — Deterministic base forecaster (the baseline)
Combine L1 into a base per-horizon return distribution with a **regularized, regime-conditioned** combiner (start simple: sector-neutral weighted-z composite → return; upgrade to elastic-net/gradient-boost only if it beats the simple version out-of-sample). This is the **falsifiable floor** — a real quant model. Zero LLM. It is *also* a shippable product on its own if the LLM adds nothing.

**FIRST SCORECARD RESULT (2026-07-15, commit `5a8a00f5`, memorization-free, 178×quarterly):**
The floor is **momentum, not fundamentals.** A dollar- and sector-neutral **momentum long-short book** delivers **net-of-cost Sharpe ≈ +1.1** at the 90d quarterly horizon — the first defensible positive. The **fundamental-tilted composite FAILS the kill-gate**: it does not beat momentum, it *significantly degrades* it (composite IC ≈ 0 vs momentum ≈ +0.07; diff negative, p<0.05). So **L2 = momentum**; PIT quality/growth/value are **not additive** at defensible (un-fitted) weights. Momentum's long-only index-beating is **levered beta (β≈2.2), not alpha** — the genuine alpha is in the beta-stripped L/S book. ⇒ **The bar L3 (and any real-economy signal) must clear is momentum's ~+1.1 net L/S Sharpe: it must be shown to ADD to momentum, not dilute it.** Caveats: n=10 rebalances, bull-market sample (market-neutral numbers are the robust ones), earnings-yield feature noisy.

**DEMAND-SURPRISE ablation (2026-07-15, commit `5a8a00f5`→`3be7cd5f`):** The one honestly-PIT real-economy signal in prod — earnings/revenue **surprise** from `earnings_actuals` (`demand_signals`) — was ablated against the momentum floor. **It does not add; at 180/365d it significantly *degrades* momentum** (90d: MOM+DEM net L/S Sharpe 1.073 ≈ MOM 1.07, IC add-diffs non-significant & slightly negative; 180/365d: sn-IC add-diffs significantly negative, p≤0.03). Estimate-*revision* momentum — the better forward-demand proxy — is **not PIT-backtestable** (`consensus_estimates` isn't vintaged) and is forward-ledger-only. **The cheap deterministic levers are now exhausted: fundamentals and demand-surprise both fail to add to momentum.** Remaining orthogonal levers (macro/sector/value-chain demand; revision momentum) require either deploying the ship-dark FRED substrate PIT, or a forward ledger — not another backtest.

### L3 — LLM analyst pod — NARROWLY SCOPED (2026-07-15)

**Scoping rationale (this is the crux of the whole design).** A real analyst's alpha
comes disproportionately from **proprietary, non-public information** — channel
checks, expert networks, management access, alt-data. The LLM has **none of that**;
it sees only public PIT data. And we proved empirically that "an LLM reasons over
public fundamentals" has **no memorization-free edge** — because public fundamentals
are largely priced, so the LLM can only re-derive what's known (no edge) or recall
the outcome (memorization). Therefore the LLM must **not** be used to re-analyze
fundamentals — that is L2's job and the LLM is redundant (and edgeless) there.

**The LLM's mandate is restricted to the two-and-a-half things where it can plausibly
add value a static quant model and a single human cannot:**
1. **Orthogonal-data integration** — turn the one genuinely orthogonal, forward,
   quantified input we can feed it (the **real-economy / forward-demand** stream, our
   closest proxy to a proprietary information edge) into a per-name view, *including
   cross-universe value-chain propagation* (route a demand shock to second-order
   winners/losers across all 178 names — a graph no human holds at once).
2. **Regime-conditional weighting** — decide *which* deterministic signals to trust for
   *this* name in *this* regime (cyclical-at-peak → discount momentum; secular grower
   → weight revisions), a conditional the static combiner in L2 can't express.
2½. **Catalyst framing** — flag upcoming PIT-known events and likely direction (a thin,
   optional role).

**Explicitly DE-SCOPED** (do NOT ask the LLM to do these — they are L2's job or
edgeless): re-analyzing/scoring fundamentals, computing valuations or DCFs, producing
prices, restating quality/value/growth judgments the factors already capture.

**Value proposition = breadth × consistency, not depth.** The LLM won't out-*inform* a
human specialist; it out-*scales* one — the same methodology across 178 names, no
behavioral bias. Modest per-name lift × breadth = Information Ratio.

**Output & guardrails.** A single **PM synthesizer** integrates (a) the L2 base and (b)
the orthogonal-demand + regime signals, and emits a **bounded tilt** on the L2 base
(±X% cap) + a scenario distribution + a variant-vs-consensus statement — never a
free-form price. Only PIT data; deterministic tools for all math; cutoff-matched at
eval time. **If L3 does not beat L2 on net-of-cost alpha/IR (the L5 ablation), the LLM
pod is theater and we ship L2.**

### L4 — Deterministic pricing, calibration, AND portfolio construction (the output)
The output is not a ranking — it is **portfolios an investment desk could run.** Combine base ⊕ bounded tilt into a scenario mixture, price to p10/p50/p90 (calibrated with the **A/B overlays**), then construct, each rebalance:
- **Long-short, dollar- and sector-neutral** — the pure-alpha book: weight ∝ cross-sectional demeaned signal, gross-scaled, position/sector caps, turnover-controlled.
- **Long-only tilt vs an equal-weight benchmark** — the beat-the-index book: benchmark + bounded active tilt.
- Risk-budgeting (inverse-vol or forecast-variance from the distribution), position caps, and a turnover penalty so the books are *implementable*, not paper.
Built in `portfolio_metrics.py`.

### L5 — Evaluation: the FULL institutional scorecard (5 dimensions)
The bar is an institutional desk: **alpha and reward-vs-risk that beat the market AND analysts**, memorization-free. On the **178-name universe × quarterly anchors** (≤90d horizon → non-overlapping rebalances → a real return series), with cutoff-matched models, we score five dimensions:

| # | Dimension | Metrics |
|---|---|---|
| 1 | **Forecast quality** (accuracy + calibration) | CRPS, p10-p90 coverage, abs-p50 error, magnitude corr |
| 2 | **Selection skill** (ranking) | pooled IC, within-sector IC, directional hit-rate, breadth |
| 3 | **Alpha / economic value** | portfolio ann. return, **market-model alpha**, ann. excess vs market, L/S spread |
| 4 | **Risk-adjusted performance** | **Sharpe, Information Ratio**, Sortino, max drawdown, Calmar, vol/tracking-error |
| 5 | **Implementability & robustness** | turnover, **net-of-cost** return, capacity, regime/sub-period stability, **vs-analyst-consensus** book |

Two benchmarks, always: the **equal-weight market** (beat the index on alpha/IR) and an **analyst/consensus-tilted book** (beat the Street). 

- **Ablation ladder** on every dimension: momentum → L2 base → L2 + each analyst → full pod. A layer ships only if it adds **significant, memorization-free lift** — and lift now means *portfolio* lift (alpha/IR after cost), not just IC.
- **Headline gates:** does L2 (deterministic) beat momentum *and* the market on net Sharpe/IR? Does L3 (LLM pod) beat L2 on net alpha? Does the book beat the analyst-consensus book? If L3 doesn't beat L2 on risk-adjusted, net-of-cost portfolio performance, the LLM analysts are theater and we ship L2.

### Success criteria (what "works" means)
A design layer is a keeper only if, memorization-free and net of cost, its **long-short book has a positive, significant Information Ratio** and its **long-only book has positive market-model alpha vs the equal-weight index**, *and* it beats the analyst-consensus book — sustained across sub-periods, not one regime. Per-name IC is necessary but not sufficient; the portfolio scorecard is the arbiter.

## 3. What plugs in from the repos (reuse, don't rebuild)

| Need | Existing machinery |
|---|---|
| PIT fundamentals + leak audit | `pit_fundamentals` (built this session) |
| PIT eval context / realized (any horizon) | `pit_context` (built this session) |
| Real-economy demand signals | real-economy-depth program (`industry_outlook`, `value_chain_winners_losers`, `get_forward_demand`, FRED substrate) — **make PIT** |
| DCF / reverse-DCF / scenario / factor / technical tools | Lead Analyst's 23 tools (`analyst_tools.py`) |
| Base rates / reverse-DCF spine | expectations engine (`expectations/*`) |
| Tail calibration | A/B overlays (`v4_sota_sector_neutral_repair`, `v4_sota_width_calibration`) |
| Cutoff-matched LLM seats | `v4_comparative_ranking` `--model` + OpenRouter path |
| Full metric suite + significance | `forecast_significance` (ranking/economic/directional/magnitude + CRPS) |
| Portfolio construction + alpha/risk-adjusted metrics | `portfolio_metrics` (L/S + long-only, Sharpe/IR/alpha/drawdown/turnover/net-of-cost) |
| Universe + anchors | `research_config` (178 names, quarterly) |

## 4. Build sequence (incremental, each falsifiable)

1. **L1 + L2 first, zero-LLM.** Build the deterministic signal substrate + base forecaster; measure vs momentum on the 178×quarterly grid, full suite. *This is the honest floor and possibly the whole product.* Kill-gate: if L2 can't beat momentum, the signals are weak and we rethink L1.
2. **Add the Demand analyst only** (L3, one analyst) as a bounded tilt; ablate vs L2, cutoff-matched. This is the core hypothesis: *does real-economy demand judgment add orthogonal, memorization-free lift?* If yes → the design is validated in principle.
3. **Add analysts one at a time**, each ablated; keep only those that add significant lift. Add the PM synthesizer.
4. **L4 calibration** + full distribution metrics.
5. **Forward ledger** on the frontier model for the final, public claim.

## 5. The one-sentence thesis

*Independent PIT signals (technical + fundamental + revisions + real-economy demand + regime), combined by a deterministic base model, then tilted by cutoff-matched LLM analysts who integrate qualitative real-economy/competitive judgment via deterministic tools — with every layer's contribution proven memorization-free against the layer below.*
