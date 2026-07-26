# Next Candidate Pods — Research v1 (2026-07-26)

## Context

The EXTENSION-3/4 sweep is closed. Admitted decorrelated streams: **equity ensemble, sector-rotation,
cross-asset trend (TSMOM), bond carry**; **options-flow** forward-tracked (orthogonal, edge confirmed
real-not-beta); **VRP short-vol, cross-asset-carry-v2, and all four equity-selection signals
(rating_drift/forensic/assumption/insider) REJECTED**. The equity side is exhausted — every
equity-selection signal is either correlated to the equity book or already a seat.

**So the next unit of breadth must come from a DIFFERENT return driver, a DIFFERENT instrument, a DIFFERENT
construction, or a DIFFERENT return-window — never another equity-selection signal.** Every candidate below is
gated by the same machinery: `pod_orthogonality` (corr-to-ensemble) + `pod_admission` (directional corr gate,
crisis-hedge branch) — admit only if genuinely decorrelated WITH edge, or a crisis hedge.

## Data readiness — VERIFIED read-only against prod Neon, 2026-07-26

**Deep, backtestable (the gate):**
- **Commodities:** DBC (2006), USO (2006), GLD (2004), SLV (2006), DBA (2007), BNO (2021), VNQ REIT (2004).
- **Vol:** VIXY (2011), SVXY (2011) ETFs; **VIXCLS in FRED to 1990** (the index — deep signal, shallow instrument).
- **Rates/credit:** TLT/IEF (2002), AGG (2003), HYG/LQD (2007/2011). FRED: **T10Y2Y (curve, 1990)**,
  **T10YIE (breakeven inflation, 2003)**, BAA10Y (credit, 1990), DTWEXBGS (broad dollar, 2006), DCOILWTICO, VIXCLS.
- **Equity OHLC:** `sharadar_sep` has **open/high/low/close** deep (2000s+) → the **overnight-return premium is
  backtestable with data in hand**.
- **Microstructure:** `finra_short_interest`, `finra_daily_short_volume`, `sec_fails_to_deliver`, `stock_splits`
  tables exist BUT are **single-snapshot only** (VERIFIED 2026-07-26: finra_short_interest = just 2026-06-15,
  sec_fails_to_deliver = just 2026-05-29) — NO history, so a short-interest pod is **backfill-gated like insider**,
  not the "near-free" check first assumed. FINRA/SEC publish these historically → a bounded crawl could deepen them.

**Shallow / missing (a backfill gates these):** single-currency FX ETFs (FXE/FXY/FXB/FXF/FXC/FXA/CEW — only
2024-09+), TIPS ETFs (TIP/SCHP MISSING), mid-term vol (VXZ/VIXM MISSING), most 2nd-tier commodity ETFs
(GSG/PDBC/DJP/CPER/DBB/CORN — 2024-09+). No options-IV, no M&A/deals feed, no convertibles.

## Ranked candidates (orthogonality × data-in-hand × robustness × build cost)

| Pod | Return driver / axis | Orthogonality prior | Data | Robustness | Build |
|---|---|---|---|---|---|
| **Cross-asset value / GTAA** | relative-value across asset classes (contrarian) | MED-HIGH (contrarian ⟂ the trend/carry momentum family) | ✅ deep (2002-06+) | HIGH (monthly, low turnover) | LOW |
| **Long-vol / tail hedge** | convexity — pays in fast crashes | HIGH negative (crisis-hedge branch) | ✅ VIXCLS 1990 + VIXY/SVXY 2011 | MED (carry bleed; judged on ΔdrawDown) | MED |
| **Overnight-return premium** | a different RETURN WINDOW (close→open) | HIGHEST (structurally ⟂ all daily-close pods) | ✅ sharadar_sep OHLC deep | LOW-MED (high turnover, cost-fragile) | MED |
| **Commodity momentum/curve** | commodity roll/momentum | MED (overlaps trend's cross-asset TSMOM) | ✅ ~5 deep names | MED | LOW |
| **Short-interest / FTD / squeeze** | crowded-short microstructure | MED (equity → book-corr RISK, per rating_drift) | ✅ FINRA + FTD tables | MED | LOW-MED |
| **FX carry** | currency carry | MED (crisis-correlated) | ❌ single-ccy ETFs shallow | — | gated on backfill |
| **Inflation / breakeven** | real-rate / breakeven | MED (may overlap carry) | ⚠️ T10YIE signal but TIP MISSING | — | instrument-gated |
| **Merger-arb / event-driven** | deal-completion risk | HIGH | ❌ no deals feed | — | deferred |
| **Options skew / gamma / dispersion** | dealer positioning (IV) | HIGHEST | ❌ needs IV (Databento/ORATS $) | — | deferred (data cost) |

## The three worth building (cheapest-falsification-first)

> **BUILT + FALSIFIED 2026-07-26 (`evals/value_gtaa_pod.py`, commit pending):** the value pod is beautifully
> DECORRELATED (corr −0.30 to the hedge sleeve; −0.29 trend, −0.22 rotation, −0.12 carry, +0.21 SPY) but has
> NO EDGE in-sample (net Sharpe **−0.33**, maxDD −0.53, 2010-2026). `pod_admission` REJECTS — a decorrelated
> money-loser dilutes. The negative Sharpe is a regime story (2010s were a momentum decade; cross-asset value
> had a historic drawdown). **Same failure mode as forensic/carry-v2/insider: decorrelation is plentiful on this
> data; decorrelated-WITH-EDGE is exhausted.** Kept as code (forward-trackable) but NOT admitted/sealed. → This
> makes **#2 (long-vol tail hedge) the most promising remaining candidate**, because its admission goes through
> the crisis-hedge branch and does NOT require standalone alpha — exactly the wall every rejected pod hit.

### 1. Cross-asset VALUE / GTAA pod (BUILT — REJECTED: decorrelated but no edge)
`evals/value_gtaa_pod.py`, `xasset_value:v1`. A relative-value tilt ACROSS asset classes (equities SPY, bonds
TLT/IEF, commodities DBC/GLD, REITs VNQ), long the cheap asset class / short the rich, by a valuation z-score:
equity earnings-yield vs the 10y (Fed-model gap), bond real-yield, commodity vs its own trailing-real-price,
REIT yield. **A CONTRARIAN construction** → structurally decorrelated from the two momentum-family pods
(trend, carry). Monthly, low turnover, deterministic, PIT (FRED/prices `<= anchor`). Backtest deep (2006+, spans
2008/2015/2018/2020/2022). GATE on corr-to-ensemble + corr_to_SPY + per-regime. Clone `rotation_pod` structure.
Zero new data.

> **BUILT + FALSIFIED 2026-07-26 (`evals/tailhedge_pod.py`, commit aa005059):** the hedge property is REAL
> (corr_to_SPY −0.615, invested only 35% of the time so the VIXY bleed is contained) but it does NOT clear the
> bar. Overlay vs SPY (10%): maxDD −24.8%→−23.9% (only 0.9% shallower, under the 1% crisis-hedge bar), Sharpe
> 0.83→0.93 (a real vol-DAMPENER) but annual return 12.5%→10.3%. Overlay vs the existing hedge sleeve: maxDD
> −12%→−22.5%, Sharpe 0.04→−0.12 — it HURTS. The book ALREADY has crisis protection (trend/rotation/carry) that
> hedges WITHOUT the VIXY carry bleed, so a long-vol overlay is redundant and harmful to it. `pod_admission`
> REJECTS. **Even the one candidate designed for the crisis-hedge branch fails → the pod frontier on this data
> is effectively closed.**

### 2. Long-vol / tail-hedge pod (BUILT — REJECTED: real hedge, but redundant with the existing sleeve)
`evals/tailhedge_pod.py`, `long_vol_tail:v1`. The book has NO fast-crash hedge — trend is a SLOW crisis hedge
(catches sustained selloffs, misses gaps like Feb-2018 / Mar-2020). A risk-managed long-vol sleeve (small long
VIXY, sized by VIX term-structure/momentum from VIXCLS so it is only held when vol is cheap AND a regime signal
warns) catches the fast gap. **Deliberately negative-carry** → judged on COMBINED drawdown reduction, not
standalone Sharpe (pod_admission's crisis-hedge branch — the one insider/short-VRP could not use). The prior VRP
rejection was SHORT vol (wrong sign, −92% tail); this is the OPPOSITE, a hedge by construction. Report the
carry-bleed and the crash-regime payoff explicitly; the risk is a persistent drag if the timing adds no value.
Backtest 2011+ (VIXY) across every vol spike.

> **BUILT + FALSIFIED 2026-07-26 (`evals/overnight_pod.py`, commit 19bdea82):** the premium is REAL but
> UNCAPTURABLE. Gross Sharpe 1.10, annRet 7.45%, mean IC +0.052 (a genuine, orthogonal, cross-sectionally
> predictable overnight premium) — but breakeven is **1.49 bps/trade** and the book round-trips DAILY, so at
> realistic ~2-5 bps costs it is net-negative (net Sharpe 1bps 0.36 / 3bps −1.13 / 5bps −2.64). Killed on costs.
> The LAST axis reachable with data in hand → the pod frontier on this data is definitively closed.

### 3. Overnight-return premium pod (BUILT — REJECTED: real gross signal, uncapturable net of daily costs)
`evals/overnight_pod.py`, `overnight_premium:v1`. Historically ~all of equity's return accrues OVERNIGHT
(close→open); intraday (open→close) is ~flat. A cross-sectional pod ranking names by their overnight-vs-intraday
spread is **structurally orthogonal to EVERY daily-close-to-close pod we have** (different return WINDOW, not a
different signal on the same returns) — the highest-orthogonality equity-universe candidate for exactly that
reason. Data in hand (`sharadar_sep` open+close). **The whole question is net-of-cost survival**: daily
hold-overnight/exit-at-open is turnover-heavy and the premium is often eaten by the bid-ask — so the backtest
MUST lead with net-of-cost at realistic spreads + the market-level-vs-cross-sectional decomposition, and kill it
if it doesn't clear costs. High orthogonality, high cost-fragility — falsify hard.

## Cheap parallel check (no build)
**Short-interest / FTD corr-to-ensemble** — `finra_short_interest` + `sec_fails_to_deliver` are in hand; a
crowded-short signal MIGHT be a distinct microstructure driver OR might be book-correlated like rating_drift.
It's an equity signal so the prior is redundant, but the measurement is nearly free (score on the easy_games
grid → `pod_orthogonality`). Run it before committing to a build.

## Honest meta-finding — the pod frontier on this data is CLOSED (all 3 built + falsified 2026-07-26)
The three distinct axes reachable with data in hand were built and ALL rejected, exhausting three failure modes:
- **No edge** (value; and earlier forensic/carry-v2/insider): decorrelation is plentiful, decorrelated-WITH-edge is not.
- **Redundant with the existing hedge** (tail): the book already has crisis protection (trend/rotation/carry)
  that hedges without the VIXY carry bleed; a long-vol overlay dilutes it.
- **Real but uncapturable** (overnight): gross Sharpe 1.10 / IC +0.052, but breakeven 1.49 bps/trade on a
  daily-round-trip book -> net-negative at realistic costs.

**Beyond these, new breadth requires new data**: options IV (skew/gamma/dispersion — the Databento/ORATS
decision), a deals feed (merger-arb), or FX/TIPS/short-interest backfills. The build-more-pods lever is spent.
The load-bearing next step is the **forward ledger** (sole arbiter; first 90d reads ~2026-10, 365d ~2027-07) —
not another pod. The admitted book stands at 4 decorrelated streams (equity ensemble / rotation / trend / carry)
+ options-flow forward-tracked.

## Discipline (unchanged)
Every pod gated by `pod_orthogonality` corr-to-ensemble + `pod_admission`. Backtest to FALSIFY (walk-forward,
anchor-block bootstrap CI + MDE, per-regime, net-of-cost). PIT everywhere. Deterministic → clean (no LLM-cutoff
firewall needed). Additive + env-gated; **no `fly deploy`**; **NEVER trades or moves money**; Co-Authored-By
trailer; canonical repo only.
