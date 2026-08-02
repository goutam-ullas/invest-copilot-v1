# Options-Data Feasibility Spike — Go/No-Go for a Backtestable Options Pod (v1, 2026-07-24)

**Question:** can we backfill historical options data cheaply enough to make a *backtestable* options-flow/vol
"pod" for the systematic equity book (per the orthogonal-pods plan, `orthogonal-pods-research-v1.md`)?

**Answer: GO — but not the way the standing note implies.** Do **not** build a Black-Scholes IV re-solver. Two
cheap lanes give a backtestable options signal almost immediately: (A) a **volume-ratio pod** (put-call /
option-to-stock volume) from **Polygon options day-aggregate flat files we already pay for — $0 incremental**, no
IV needed; and (B) if a *vol/skew* signal is wanted, **buy ORATS near-EOD** (clean IV+greeks+OI, survivorship-free,
2007+) for **~$599 one-time + $99/mo** — an order of magnitude cheaper and cleaner than building the re-solver.
Start with Lane A. Deterministic market data has no LLM-firewall problem, so a clean historical backfill **is** a
valid backtest — that's the upside.

> **Probe status (transparency):** the live Polygon probe was **attempted but not completed**. The local
> `services/.env` carries a **stale/rotated key** (`pk_…`, len 50) that returns `401 Unknown API Key` on every
> endpoint incl. basic equity aggs; the working key is a **Fly secret** (`POLYGON_API_KEY`, digest `c63bd21…`), and
> running a probe on the prod machine was blocked by the environment's safety classifier. I substituted the
> **authoritative Massive/Polygon API docs** (schema questions are actually *more* reliable from the spec than from
> one probe) **plus the Fly secret inventory**, which is itself strong tier evidence. The single remaining empirical
> gap — our exact options *tier* (history depth) — is verifiable read-only in one command (§6). A ready-to-run probe
> sits at `scratchpad/probe_options.py` (point it at a valid key).

---

## What we already have (code audit — confirmed this session)

- **Scoring engines exist + wired:** `options_flow_sentiment.py`, `dealer_gamma.py`, `iv_surface.py`,
  `expectations/options_implied.py`. The gap was never the scorer.
- **Zero persisted, dated options data.** `data/market_data.py:1839 fetch_options_flow_signal` →
  `integrations/polygon.py:get_options_snapshot` calls `/v3/snapshot/options/{sym}` **live, now-only, and discards
  it** (5-min in-memory cache; only the derived symbol-level `options_flow_sentiment_scores`, migration
  `v20260607_0169`, persists). **Polygon historical option aggregates (`/v2/aggs/ticker/O:…`) are not wired.** → no
  history → not backtestable today. Confirmed.
- **Account entitlements (Fly secret inventory):** `POLYGON_API_KEY`, **`POLYGON_S3_ACCESS_KEY_ID` +
  `POLYGON_S3_SECRET_ACCESS_KEY`** (⇐ **Flat Files / bulk-S3 product is entitled**), plus the rate-limit tunables.
  The prod code already runs `/v3/snapshot/options` (needs a paid **Options** plan) and holds 2.3M equity price
  rows. **So this is a real paid Polygon/Options account with Flat-Files access** — the bulk backfill path is open
  to us without buying anything new.

---

## Q1 — What does Polygon return for HISTORICAL options? (IV/greeks/OI included or omitted?)

**Omitted. Historical aggregates are OHLCV-only.** Per the spec (`/v2/aggs/ticker/O:{contract}/range/…`), the
response schema is exactly: `o, h, l, c, v` (OHLCV), `vw` (VWAP), `n` (# transactions), `t` (ms timestamp) —
**no greeks, no implied volatility, no open interest.** Same for the bulk **day-aggregate flat file**: 8 columns
(`ticker, volume, open, close, high, low, window_start, transactions`) — no OI/greeks/IV (and no VWAP in the flat
file). History **dates back to 2014-06-02**, plan-gated: ~2 yrs on Starter, **all history on Advanced/Business**.

IV/greeks/OI exist **only in the *snapshot*** (`/v3/snapshot/options/{underlying}` → `implied_volatility`,
`greeks.{delta,gamma,theta,vega}`, `open_interest`, `day.*`) — and the snapshot is **current-only**. There is **no
historical-snapshot / historical-IV / historical-greeks REST endpoint on Polygon.** OI in particular is an
OCC-sourced daily figure Polygon attaches to the live snapshot; it is **not** in the OPRA-sourced flat files at all.

→ **To get historical IV/greeks/OI from Polygon you must reconstruct them (IV/greeks) or source OI elsewhere.**
This is the crux of the whole spike.

## Q2 — The IV re-solve path (Black-Scholes from OHLCV): how hard / how leaky?

**Feasible but leaky and noisy — not worth building given Lane B costs $599.** To re-solve IV per contract-day you
need: underlying PIT price (✓ `market_price_daily`), strike + expiry (✓ parse from the `O:…` ticker), PIT risk-free
(✓ we have DGS via FRED/`macro_panel`), and dividends + **borrow/hard-to-borrow rate** (⚠️ partial / missing).
Leaks, in order of severity:

1. **American exercise.** US single-name equity options are American → closed-form Black-Scholes is wrong,
   especially puts and names near ex-div. Correct IV needs a binomial/CRR or Barone-Adesi-Whaley solver per
   contract-day. Doable, but real code + CPU (our Fly worker is CPU-throttled — memory `fly-worker-cpu-throttled`).
2. **Stale/wide EOD price.** The flat-file `close` is the **last trade**, which for illiquid strikes can be hours
   stale with a wide bid-ask. IV solved off a stale last-trade is noisy — precisely the failure ORATS engineers
   around by snapshotting a **mid, 14 min before the close**. We cannot reproduce that from day-aggs.
3. **Borrow rate.** Missing borrow biases IV/put-call parity for hard-to-borrow names. OptionMetrics sells "IvyDB
   Borrow Rate" as a *standalone product* precisely because this input is hard — a tell that DIY here is a tar pit.

→ **Verdict: skip the re-solver.** If we only need *direction* (skew sign, call-minus-put IV) the noise is more
forgiving, but it's still strictly worse than buying clean IV for $599. Re-solving is the expensive, leaky path.

## Q3 — Expired-contract survivorship: can we enumerate the full historical universe?

**Yes — cleanly.** `/v3/reference/options/contracts` takes **`expired=true`** and returns every contract that ever
listed (`ticker, underlying_ticker, strike_price, expiration_date, contract_type`), back to **2014-06-02** (all
history on Advanced/Business). So we can build a **survivorship-free** contract master per underlying per PIT date
and only then pull aggregates — no dead-contract bias. (Lane B / ORATS is survivorship-free by construction —
their archive already includes expired strikes.) **Survivorship is a solved problem on either path.**

## Q4 — Storage scale + the CHEAPEST backtestable signal

**Storage (rough, order-of-magnitude):**
- *Full OPRA day-aggregate archive, 2014→now:* ~1M+ contract-day rows/trading day × ~2,900 days ≈ **~0.1–0.15B rows,
  ~150 GB raw CSV / ~25–35 GB gzip**; in Postgres w/ indexes ~60–100 GB. Heavy for Neon — don't do the full universe.
- *Demand-driven (our ~476-name coverage universe):* ~200–600 traded strikes/name/day → a **2-yr** backtest window
  ≈ ~50–90M rows ≈ **a few GB**; full 12-yr ≈ ~0.4–0.5B rows ≈ ~15–25 GB. **Feasible** — mirrors our demand-driven
  discipline. (Re-solving IV adds ~5 float cols ≈ +40 B/row, roughly doubles it.)
- *Minute aggs:* ~50–100× day-aggs → **don't**; a daily-rebalanced pod needs only day-aggs.
- *Tick trades/quotes flat files:* terabytes — **out of scope**.

**Cheapest backtestable signal = a VOLUME ratio, needs NO IV:** the **option-to-stock volume ratio (O/S)** and the
**put-call volume ratio** need only contract `volume` (from the free day-aggregate flat file) + underlying volume
(✓ we have it). This directly operationalizes **Johnson & So (2016, JFE)** — the O/S ratio predicts the cross-section
incrementally to size/BM/momentum — the exact orthogonality claim in the pods memo. **$0 incremental data, no IV
re-solve, backtestable now.** The full IV-skew signal (Tian & Wu; Fu et al.) is the *expensive* one — it needs clean
historical IV, i.e. Lane B (ORATS), not a DIY solver.

## Q5 — Specialist vendors vs building the archiver

| Option | IV/greeks/OI | Survivorship-free | History | Cost | Eng effort |
|---|---|---|---|---|---|
| **Build on Polygon (own tier)** — volume ratios | volume only (no IV) | yes (enumerate expired) | 2 yr (our tier) → all-history if we bump to Advanced ~$199/mo | **$0 incremental** | Low–Med (flat-file loader + dated table) |
| **Build on Polygon + re-solve IV** | re-solved (leaky) | yes | same | $0 incremental | **High** (American solver, borrow, noise) — *not recommended* |
| **ORATS near-EOD** | **✓ IV + full greeks + OI, per-strike** | **yes** | **2007+ (15 yr)**, 5,000+ symbols | **~$599 one-time archive + $99/mo** | **Very low** (load CSVs) |
| ORATS 1-min intraday | ✓ | yes | Aug-2020+ | ~$1,500 one-time + ~$199/mo | Low (bigger data) |
| **OptionMetrics IvyDB** | ✓ (academic gold standard, incl. borrow) | yes | 1996+ | commercial: **not public, ~5-figure/yr**; academic via WRDS (yearly-updated) | Low, but $$$$ |

**Read:** For a *backtestable IV/skew* pod, **ORATS near-EOD is the obvious buy** — pre-computed IV+greeks+OI,
survivorship-free, 2007+, for **~$599 + $99/mo**. It eliminates Q2 (no re-solver) and Q3 (survivorship) in one
move, for less than a day of eng time's worth of money. OptionMetrics is the academic standard and the only one
bundling borrow, but commercial pricing is 5-figures/yr — overkill for a pod prototype. Building the re-solver on
Polygon is the *worst* value: real eng + noisy IV to avoid a $599 spend.

---

## Recommendation — GO, phased, cheapest-first

1. **Lane A — volume-ratio options pod (FIRST; $0 incremental).** Wire the Polygon **options day-aggregate flat-file
   backfill** for the coverage universe into a new dated table (survivorship-free via `expired=true` contract
   master). Compute PIT **O/S ratio + put-call volume ratio**; backtest orthogonality vs {QV, momentum, ensemble}
   on the Sharadar grid; forward-ledger as `book_type="options_flow_vol"`. No IV, no re-solver, backtestable now
   (2-yr window on current tier — enough to prototype). This is the smallest real win and it directly tests a
   published orthogonal signal.
2. **Lane C — snapshot archiver (PARALLEL; cheap).** Persist the live `/v3/snapshot/options` payload
   (IV/greeks/OI — which we already fetch and *throw away*) into a dated table now, so clean **forward** IV history
   accrues under the forward-ledger discipline while Lane A matures. Can't be backtested (forward-only) but costs
   ~an afternoon and starts the vol dataset for free.
3. **Lane B — buy ORATS near-EOD (ONLY if Lane A validates orthogonality and a *vol/skew* signal is wanted).**
   ~$599 one-time + $99/mo buys clean historical IV+greeks+OI, 2007+, survivorship-free → a backtestable IV-skew /
   call-put-IV-spread pod with near-zero eng. **Do not build the BS re-solver** — this is strictly cheaper and
   cleaner.

**Do NOT:** build the American-option IV re-solver; archive minute/tick or the full OPRA universe; buy OptionMetrics
for a prototype.

**The one thing to verify (§6):** our exact Massive/Polygon **Options tier** — it sets the backtest window (2 yr vs
all-history-to-2014). Even the 2-yr floor is enough to start Lane A.

---

## §6 — Single verification step (read-only, runnable by you)

Confirm history depth / flat-file entitlement without spending anything. Either:

```bash
# On the Fly app machine (real key + S3 creds live there):
fly ssh console -a api-morning-silence-6501 -C \
  "aws s3 ls s3://flatfiles/us_options_opra/day_aggs_v1/2024/01/ --endpoint-url https://files.polygon.io"
```

or point `scratchpad/probe_options.py` at a valid key (it probes `expired` enumeration, historical `O:…`
aggregates, and the live snapshot fields, read-only). A 200 with rows on a 2024 `O:…` aggregate query confirms
REST history depth; a bucket listing confirms flat-file access + earliest date.

---

## Sources
- [Options Custom Aggregate Bars — Massive/Polygon docs (OHLCV fields, 2014-06-02+)](https://massive.com/docs/rest/options/aggregates/custom-bars)
- [Options Day-Aggregates Flat File — 8 columns, no OI/greeks/IV](https://massive.com/docs/flat-files/options/day-aggregates)
- [Options Flat Files Overview (OPRA, paid-only, S3)](https://massive.com/docs/flat-files/options/overview)
- [All Options Contracts — `expired` param, survivorship enumeration](https://massive.com/docs/rest/options/contracts/all-contracts)
- [Option Contract Snapshot — IV/greeks/OI (current-only)](https://massive.com/docs/rest/options/snapshots/option-contract-snapshot)
- [ORATS Near-EOD historical options (IV+greeks+OI, 2007+, $599+$99/mo)](https://orats.com/near-eod-data) · [ORATS 1-min intraday](https://orats.com/one-minute-data)
- [OptionMetrics IvyDB data products](https://optionmetrics.com/data-products/) · [via WRDS](https://wrds-www.wharton.upenn.edu/pages/about/data-vendors/optionmetrics/)
- [Massive (Polygon) pricing — per-asset-class ladder](https://massive.com/pricing) · [Polygon→Massive rebrand](https://massive.com/blog/polygon-is-now-massive)
- Signal basis: [Johnson & So — O/S volume ratio predicts returns (JFE 2016)](https://www.sciencedirect.com/science/article/abs/pii/S0304405X16000167) · [Tian & Wu — IV-skew cross-section](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3707006)
