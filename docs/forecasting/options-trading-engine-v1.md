# Standalone Options-Trading Engine — Feasibility (v1)

*2026-07-28. Research only; NEVER trades or moves money. Provisional — the forward ledger is the only performance arbiter.*

## The question

Can we build a **standalone options-trading engine** that profits by trading the **options themselves** —
selling premium (short-vol), directional calls/puts/spreads, straddles — as opposed to using options data as a
*signal to trade underlying stocks*?

> **Distinction from prior work.** `app/evals/options_pod.py` (`options_flow`) was a *cross-sectional equity* L/S
> pod that used put/call **volume** to pick **underlying stocks**. It was de-admitted (commit `62fd2e89`) as a
> **lookahead artifact**: `options_scores` aggregated the anchor's *own* month of put/call, so the signal
> overlapped the forward-return window; clean-PIT cross-sectional IC ≈ 0 (0.013, t=0.61). This investigation is a
> different thing — trading the contracts — and everything below is PIT-clean by construction (see §4).

## TL;DR verdict

**We CAN cheaply build and honestly *construct* an options backtest, but we CANNOT get a trustworthy *edge* out of
the data in hand.** Concretely:

1. **The enabling data is free.** Polygon OPRA flat files already carry **per-contract daily OHLCV** — we ingest
   only the aggregated volume today and discard the OHLC. Confirmed by inspecting a raw file (§1). Ingesting
   per-contract OHLCV for the liquid universe is ~$0 (already entitled, 2024-08+ rolling window).
2. **But there are no quotes, and spreads are the whole game.** Flat files are OHLCV+volume only — **no bid/ask,
   no IV/greeks/OI.** Spread must be *assumed*, not measured, and options spreads are large. The one design that
   sidesteps this is **short premium held to expiry** (pay spread once on entry; settle at intrinsic from the
   underlying's expiry spot — no exit quote needed). That is the backtest we ran.
3. **The only thing that "works" is repackaged equity beta, not an options edge.** A held-to-expiry
   cash-secured-put book shows a seductive Sharpe **2.29** — but the moment you strip directional drift by going
   delta-neutral (short strangle = the genuine variance-risk-premium harvest), the result **inverts to a loss**
   (Sharpe −0.53). The CSP profit is selling puts into the 2024–26 bull, not a vol edge.
4. **21 months is one crash-free regime** — exactly the sample in which short-vol *always* looks good until it
   doesn't. Nothing here can be validated as a standalone edge without (a) forward accrual and (b) most likely
   **ORATS** (quotes + IV) to make delta-neutral, cost-realistic, signal-conditioned strategies backtestable.

**Bottom line: not a fundable standalone engine on data-in-hand. It is gated on both spreads (need real quotes →
ORATS) and regime (need forward ledger / deeper history). Do not deploy the CSP book as "alpha" — it is a
levered-short-put beta sleeve that is *negatively* diversifying in the states that matter.**

---

## 1. Grounding: the raw flat file DOES carry per-contract OHLCV

`us_options_opra/day_aggs_v1/YYYY/MM/DD.csv.gz`, one recent day (`2026-06-15`), 384,806 contract-rows:

```
HEADER: ticker,volume,open,close,high,low,window_start,transactions
O:A260618C00115000,1,15.8,15.8,15.8,15.8,1781496000000000000,1
O:A260618C00130000,24,2.8,2.02,2.94,1.55,1781496000000000000,6
```

Per-contract **open/high/low/close/volume/transactions** — keyed by the OCC ticker
(`O:<root><yymmdd><C|P><strike*1000>`), which encodes underlying, expiry, type, strike. `options_flatfile.py`
already parses these files but keeps only aggregated volume; the OHLC is discarded. **Per-contract OHLCV is
ingestable for $0.** What is NOT present: bid/ask quotes, implied vol, greeks, open interest.

## 2. The hardest constraint, quantified: liquidity + spreads

One day, all 384,806 contracts / 4,766 underlyings:

- **Liquidity is brutally concentrated.** **94 underlyings = 80% of all option volume.** SPY 13.9M contracts,
  QQQ 7.9M, then a steep cliff. A tradeable universe is **~50–150 names**, ETF/mega-cap dominated.
- **Most contracts barely trade.** Of 384k, only 52k have volume ≥100 and 8.9k have ≥1000. The EOD "close" for a
  thin contract is a single stale print, not a fair mark.
- **The spread proxy is damning.** On the *already-liquid* subset (traded ≥10× that day, close ≥ $0.10), the
  median `(high−low)/mid` is **23%** (p25 11%, p75 46%). This is a **floor** on round-trip cost — the *quoted*
  spread you must cross is wider than the range of trades that printed. (Caveat: `high−low` also absorbs intraday
  delta drift, so it is muddy — but it makes the point: EOD-close backtests that fill at mid are fiction.)

**Implication.** Any strategy that must *close* an option position at a quoted price is un-backtestable off this
data and likely uneconomic net of real spreads. Only **hold-to-expiry short premium** survives: entry crosses the
spread once; exit is intrinsic settlement from the underlying's spot (which we have in `market_price_daily`).

## 3. The backtest — held-to-expiry short premium

`app/evals/options_shortvol_backtest.py`. 21 monthly cycles, **2024-08 → 2026-06**; universe = 11 liquid names
(SPY, QQQ, IWM + NVDA, TSLA, AAPL, MSFT, AMZN, META, GOOGL, AMD). Each monthly 3rd-Friday, sell 1-month premium
expiring the next monthly, 5% OTM, on contracts with ≥30 trades / ≥50 volume (so the entry close is trustworthy).
Hold to expiry; settle at intrinsic from the underlying's expiry spot. Returns are **per $1 of unlevered
underlying notional**. Spread modeled as a haircut `h` on the entry credit (sell below mid); **sweep h**.

| Strategy (h = 5%) | Ann. return | Sharpe (×√12) | Worst month | Win % | Beta to SPY | Alpha (ann) |
|---|---|---|---|---|---|---|
| SPY long (same months) | +21.3% | 1.49 | −6.0% | 1.00 | 1.00 | — |
| **CSP** (cash-secured put) | **+10.1%** | **2.29** | −3.7% | 76% | 0.18 | +6.3% |
| **STRANGLE** (put + call, delta-neutral-ish) | **−6.4%** | **−0.53** | −11.5% | 57% | −0.84 | +12.5% |
| **IRON CONDOR** (defined risk) | −36% | −0.94 | −31% | 43% | −2.7 | +21% |

Spread-haircut sensitivity (ann. return / Sharpe):

| haircut | CSP | STRANGLE | CONDOR |
|---|---|---|---|
| 0.0% | +11.2% / 2.52 | −4.2% / −0.35 | −3.0% / −0.08 |
| 5.0% | +10.1% / 2.29 | −6.4% / −0.53 | −36% / −0.94 |
| 10.0% | +9.0% / 2.05 | −8.7% / −0.71 | −69% / −1.77 |
| 15.0% | +8.0% / 1.81 | −10.9% / −0.89 | −102% / −2.56 |

Split-half OOS (h = 5%): CSP H1 +9.5% (Sharpe 1.65) / H2 +10.7% (3.93); STRANGLE H1 −9.0% / H2 −4.1% (negative in
both halves); CONDOR negative in both halves.

### What this actually says (the honest reading)

- **CSP's Sharpe 2.29 is a mirage of beta + a benign regime.** It survives cost (still 1.81 at a punishing 15%
  haircut) because it is one leg held to expiry — so cost is *not* what kills it. What kills it as an *edge* is
  that **it is not an edge**: strip the directional drift by selling both sides (strangle — the true
  variance-risk-premium harvest) and the P&L **inverts to a loss**. The CSP is a levered-short-put *beta sleeve*
  (it earns by selling puts into a rising market), dressed up as alpha by a low unlevered vol and a crash-free
  window.
- **The genuine vol premium was *negative* this window.** The delta-neutral strangle lost money because 2024–26
  delivered violent up-moves (SPY +12.9% Apr-25, +9.5% Mar-26) that ran over short calls (strangle beta −0.84).
  This is regime, not a permanent fact — but it means *the data in hand cannot even show a positive VRP*, let
  alone a tradeable one.
- **Multi-leg is dead on cost.** The iron condor's return is per unit of (small) width — implicitly levered — and
  it pays spread on 4 legs. It is hopeless at any realistic haircut. Defined-risk structures need *tight quoted
  spreads*, i.e. real quotes (ORATS), to have any chance.
- **Even as a portfolio pod, CSP fails the track's bar.** Its 0.18 beta is not benign diversification — the short
  put breaches *precisely* when equities fall, so its correlation to the book spikes in exactly the crisis states
  a pod is supposed to hedge. It is negatively diversifying when it matters (cf. the index short-vol finding:
  "+0.587 equity beta, −92% volmageddon tail").

## 4. PIT integrity (why this is not a repeat of the de-admitted pod)

- **Entry** uses only entry-day data (the contract's close on the 3rd Friday) to set the credit and choose the
  strike from that day's spot. **Exit** uses only the *expiry-day* underlying spot for intrinsic settlement. The
  signal (here: "it is a roll date") and the return window do not overlap.
- **Split-half OOS** (first ~10 months vs last ~11) preserves the sign of every strategy — the CSP is positive in
  both halves, the strangle/condor negative in both. There is no in-sample-only illusion being masked; the
  finding (CSP = beta, strangle = negative) is stable across the split.
- There is **no cross-sectional signal aggregated over the holding window** — the exact bug that inflated
  `options_flow`. This is a structural premium harvest, not a predictive score.

## 5. Data-requirements recommendation (a spend decision — not assumed)

| Option | Cost | Unlocks | Verdict |
|---|---|---|---|
| **Per-contract OHLCV ingest** (flat files) | **$0** (entitled) | Hold-to-expiry short-premium backtests; entry marks for liquid near-ATM contracts; a persisted `options_contract_daily` table for reuse | **Do it if we pursue** — but §3 shows it does not, by itself, reveal an edge |
| **ORATS** | ~$599 one-time + $99/mo, 2007+ | Real **bid/ask** (cost-honest multi-leg / condors), **IV + greeks** (delta-hedging, realized-vs-implied vol timing, delta/vega-neutral vol harvest), **OI**, and **~18 years / multiple regimes** (2008, 2018 volmageddon, 2020) for actual cross-regime validation | **The only route to a defensible options edge.** This is what makes the *genuine* strategies (delta-neutral VRP, vol-timing, defined-risk with true spreads) both backtestable and cross-regime-validatable |
| **Databento OPRA full history** | ~$61k | Tick/quote depth | **No** — priced out; not needed at this stage |
| **Black-Scholes IV re-solve off EOD closes** | $0 (compute) | A DIY IV proxy | **Avoid** — a tar pit (American exercise, stale EOD prints, missing borrow); previously ruled out |

**Framing the ORATS decision honestly:** ORATS is ~$1.8k/yr. It would let us test the *real* options edges (not
the beta-laden CSP) with true costs across real crashes. But it is only worth buying if we have a *specific
hypothesis* it would confirm — and §3 gives weak priors: the one regime we can see shows the vol premium negative
and the profitable book indistinguishable from levered beta. **Recommendation: do NOT buy ORATS yet.** First, if
there is appetite, stand up the $0 per-contract OHLCV ingest and let a *paper, hold-to-expiry, delta-neutral*
short-vol book **accrue on the forward ledger** for 2–3 quarters. If forward VRP is visibly positive and
orthogonal to the equity book, *then* ORATS pays for itself by enabling cost-honest, cross-regime validation. If
not, we have spent $0.

## 6. Recommended next steps

1. **Do not deploy the CSP book as alpha.** It is a beta sleeve with a crash-fragile tail and negative crisis
   diversification. If we ever want short-put *income* it must be sized/labeled as levered equity beta, not edge.
2. **(Optional, cheap) Persist per-contract OHLCV for the liquid ~100 names** into `options_contract_daily`
   (additive, env-gated), so the backtest is reproducible/auditable and a forward paper book can mark daily. Scope
   it to near-ATM contracts at monthly expiries to keep it tiny.
3. **(Optional) Seal a forward paper track for a *delta-neutral* held-to-expiry short-strangle** on SPY/QQQ/IWM,
   net of a conservative haircut, and let the ledger arbitrate whether VRP is positive *forward* (the in-sample
   window says no). This is the only honest way to build evidence without spending.
4. **Gate any ORATS spend on that forward signal**, per §5.
5. **Everything intraday / market-making / gamma-scalping is out** — needs quote infra + intraday data this track
   does not have and should not buy speculatively.

## Appendix — reproduce

```bash
# On the Fly worker (holds Polygon S3 creds + co-located Neon), ship over stdin, run detached:
python -m app.evals.options_shortvol_backtest
```

Files: `app/evals/options_shortvol_backtest.py` (this backtest), `app/evals/options_flatfile.py` (S3 access +
OCC-ticker parser), `app/evals/options_pod.py` (the de-admitted cross-sectional pod — do not confuse).
