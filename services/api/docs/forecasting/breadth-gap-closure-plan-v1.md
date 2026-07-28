# Closing the Breadth Gap — Plan v1 (2026-07-28)

*Synthesis of three research passes (prior-pod consolidation, professional breadth framework, live data inventory) + a measured decorrelation reading. The fund's engine, risk layer, and admission gates are already built and near-optimal; the one lever left that materially moves the book is **breadth** — more genuinely-decorrelated books.*

---

## 0. TL;DR

- We run **6 admitted pods (+ merger-arb = 7)** at a **measured average pairwise ρ = 0.04** — excellent decorrelation, better than most platforms engineer for. **Decorrelation is NOT our bottleneck.**
- At ρ≈0 the ensemble Sharpe ≈ **√(Σ Sharpeᵢ²)**, dominated by the equity leg. The bottleneck is **book COUNT × book QUALITY**: we need to **manufacture ~10–15 more moderate-edge (0.3–0.5 net Sharpe) decorrelated books.**
- The **equity / price / macro axes on the US grid are exhausted** (three recurring failure modes: no edge, redundant-with-ensemble, real-but-uncapturable). New breadth = **new instruments / new data**, built per-market/directional, PIT-verified against lookahead.
- **Honest ceiling: ~1.8–2.4 net Sharpe** — a genuine *doubling* of where we are — **not** the platforms' 2.5–3+. That gap is `s` (per-book quality from **market-making / intraday / execution**), which is structurally out of scope for an EOD/no-latency shop and correctly so.
- **Highest-leverage $0 build: the COT positioning dataset** (`cot_positioning`, 2000+, 1,173 markets) — grossly under-exploited; spans commodities/FX/rates/equity-index/vol in one dataset.

---

## 1. The math — why breadth, and how much it can give us

For `N` equal-Sharpe (`s`), equal-vol books at average pairwise correlation ρ:

> **S_portfolio = s · √( N / (1 + (N−1)ρ) )** , ceiling **s/√ρ** as N→∞.

| N \ ρ | 0.04 (ours) | 0.10 | 0.20 |
|---:|:---:|:---:|:---:|
| 7 | 2.4× | 2.1× | 1.8× |
| 20 | 3.4× | 2.6× | 2.0× |
| 50 | 4.1× | 2.9× | 2.2× |
| **ceiling** | **5.0×** | **3.16×** | **2.24×** |

**Read the columns, not the rows.** Past ~20 books the count term is nearly spent; ρ and `s` own the ceiling. At our ρ=0.04 the count lever pays *longer* than typical — but the binding truth is `s`.

**The heterogeneous-book reality (the honest version).** Our books are NOT equal-Sharpe — the equity leg dominates. At ρ≈0 the max-Sharpe combination is **√(Σ Sharpeᵢ²)**, and *how much breadth helps depends entirely on how strong the equity leg truly is*:

| Equity leg | Current √(ΣS²) | +10 books @0.4 | +20 books @0.4 | +30 books @0.4 |
|---|---|---|---|---|
| **QV proxy (~1.7)** | ~1.8 | ~2.0 | ~2.2 | ~2.4 |
| **real LLM leg (~0.57)** | ~0.85 | ~1.5 | ~2.0 | ~2.35 |

The real LLM equity leg is almost certainly the weaker one — which means **manufacturing many moderate-edge books is high-value** (0.85 → ~2.0 with 20 books). Either way the target converges: **~10–20 genuinely-orthogonal EOD books → ~1.8–2.4 net Sharpe.**

**Why not 2.5–3+ (the platforms).** They post ~2.5 from *two* multipliers: a **~2.6 standalone-Sharpe admission bar** (sourced from market-making, intraday, and execution edges) × hundreds of books at low ρ. Our AQR-quadrant `s` is ~0.4–0.7. Even *perfect* decorrelation at `s=0.6` caps near ~1.9. The delta to the platforms is `s`, and `s` comes from infrastructure (latency, financing, liquidity provision) we've deliberately not built. **Chase the reachable doubling, not the mirage.**

**One caveat the formula hides:** ρ spikes toward 1 in crises — exactly when diversification is needed. A book that is negatively correlated *in tail regimes* (a crisis hedge) is worth more than its average-ρ suggests. Regime-conditional decorrelation, not just unconditional, is the target.

---

## 2. Where we are (measured)

- **7 books:** equity (LLM `neutral_ls` ~0.57 / deterministic `qv_factor` proxy ~1.7), `macro_rotation` (sector ETF, ~0.1, crisis-hedge), `futures_trend` (14 futures TSMOM, 0.33), `carry_curve` (curve→TLT, 0.29), `long_vol_tail_mt` (VIXM, crisis-hedge), `country_rotation` (country ETF, 0.19), `merger_arb` (deal spread, 0.42, admitted in a parallel session — crisis-fragile).
- **Average pairwise ρ = 0.04** (range −0.12 to +0.26). Decorrelation is genuinely excellent.
- In-sample core **~1.15** (deterministic proxy) / **~1.57 OOS mean-variance**; **not live-confirmed** (forward ledger matures 2026-10 / 2027-07).
- The **risk/weighting layer is done**: equal-capital (sealed, Goodhart-clean) + mean-variance + risk-parity + per-pod drawdown stops as parallel tracks the ledger arbitrates.

---

## 3. The diagnosis

**Decorrelation quality is not the problem (ρ=0.04). Book count × book quality is.** We need ~10–15 *more* moderate-edge decorrelated books, and — since the equity/price axes are exhausted — they must come from **new instruments and new data**, not new equity signals. This is a *manufacturing* problem: systematically walk the families × instruments cross-product, build each per-market/directional and PIT-clean, and admit only what clears the corr-to-ensemble + edge gates.

**The block-structure trap (the discipline that keeps this honest).** Cross-instrument books *within one family* collapse into one bet: all "trend" books (equity-index / FX / commodity trend) run ρ≈0.4–0.7 and synchronize in a trending/reversal regime. So "FX trend + commodity trend + rates trend" is ~*one* book, not three. The independent-book count ≈ **families × asset-class-blocks ≈ 15–30 max** — which is exactly where the ceiling says the marginal book stops paying. **Prioritize new *families on new asset classes*, not the same family re-instrumented.**

---

## 4. The manufacturing framework

Breadth = a cross-product of **alpha families** (value, trend, carry, quality, defensive/low-vol, reversal, seasonality, event, positioning, macro-regime) × **instruments** (single-name equity, indices, sectors, countries, rates, credit, FX, commodities, vol, crypto) × **frequencies** (daily/weekly/monthly) × **universes** (US/DM/EM) × **construction** (dollar-neutral L/S, per-market directional, long-only, defined-risk).

**The four decorrelation levers to engineer low ρ deliberately:**
1. **New instruments ≫ new signals.** A new signal on the S&P is ~0.5-corr to our equity books; the *same family* on FX/commodities/credit is ~0.1. Bias hard to **new asset classes**.
2. **Directional vs demean is load-bearing** (learned 4×): cross-sectional dollar-neutral *demean strips directional/timing alpha* — build cross-asset books **per-market/directional, net-exposure allowed**. Exception: for **rotation** the demean is correct (it strips the unwanted beta, keeps the *relative* alpha). Mix both constructions on purpose.
3. **Regime-conditioning** — books whose sign flips by macro regime are conditionally decorrelated from always-on factors.
4. **Deliberately admit crisis-hedges** even at weak standalone Sharpe — their *tail-regime* negative correlation is worth more than average-ρ shows (rotation: 0.10 standalone but pays dotcom/GFC/COVID).

---

## 5. The prioritized backlog

Ranked by *(orthogonality to the existing stack) × (reachability on free/PIT data) ÷ (build effort)*. Data status verified against prod DB.

### Tier 1 — new axis, PIT-backtestable today, $0 (BUILD FIRST)

| # | Book | Instrument / family | Data (verified) | ⟂ prior | Notes |
|---|---|---|---|---|---|
| 1 | **COT positioning** ⭐ | commodities/FX/rates/index — smart-money-vs-spec extremes | `cot_positioning` 2000+, **1,173 markets**, 250k rows; `cot_managed_money` 2013+, 186k | **HIGH** | The biggest untapped dataset. Weekly, structurally ⟂ to all price pods. Temper: prior thin-snapshot COT had *weak* edge (per-market-timing +0.067) → admit on corr/crisis-hedge, not Sharpe. Build the deep cross-market COT-index properly. |
| 2 | **Credit-spread timing** | credit (new asset class) | FRED `BAA10Y` 1990+ daily (9k obs); HYG 2007+, LQD 2002+ | **MED** | Spread-*change* signal (not HY-long, which carries equity beta) → HYG vs IEF duration-hedged. |
| 3 | **Rates curvature / butterfly** | rates | Fed H15 full curve 2018+ (11 tenors) → SHY/IEF/TLT | **MED-HIGH** | `carry_curve` trades *slope* only; **curvature** is the clean ⟂ residual. |
| 4 | **Breakeven-inflation timing** | rates/inflation | FRED `T10YIE` 2003+ → TIP vs IEF | **HIGH** | Inflation-surprise axis, distinct from duration and equity. |
| 5 | **Seasonality / calendar** | any (overlay) | prices 1996/1998+ | **HIGH** | Turn-of-month, sell-in-May, FOMC-drift, futures-roll — mechanically ⟂ to every signal pod, near-zero build. |

### Tier 2 — high ⟂, small free-backfill

| # | Book | Data | Notes |
|---|---|---|---|
| 6 | **Short-interest / FTD crowdedness** | SEC FTD free-archivable to 2004; FINRA SI bi-monthly | 1 snapshot today → a short crawl makes it PIT. HIGH ⟂ (crowding ⟂ fundamentals). |
| 7 | **Universe-breadth for non-QV signals** | `sharadar_sep` 3,827 liquid names | QV already at 4,982; run **momentum / low-vol / PEAD at scale** (currently sub-scale: PEAD 54, forensic 699) — a straight IR multiplier on signals we trust. |
| 8 | **Cross-frequency clones** | existing pod signals | Weekly vs monthly trend/rotation — cheapest possible; but corr ~0.5-0.7 → *half-books* (block-structure), lower priority. |

### Tier 3 — needs spend or maturation

| # | Book | Gate |
|---|---|---|
| 9 | **FX G10 carry** | Needs a foreign policy-rate panel (FRED/BIS, ~free) + FX history backfill (`fx_rates` table is empty; FX ETFs only 2024+). Canonical ⟂ premium — worth the backfill. |
| 10 | **Commodity carry / curve** | Needs 2nd-contract futures (Norgate ~$270/yr) — the genuinely-new futures family (trend already captured). |
| 11 | **Options skew / dispersion** | ORATS ($599 + $99/mo). Gate: the standalone-options session found NO edge on flat files (no IV); skew *needs* IV. Buy only if a forward paper test justifies it. |
| 12 | **Estimate-revision momentum** | `consensus_estimates` PIT panel forward-accumulating (4mo so far) → retest ~2027. |

### Structural — do NOT chase
Market-making / liquidity provision (the biggest `s` driver), fast intraday stat-arb, the 300-team pass-through-fee funding model. These require latency/financing/inventory infrastructure and are why platform `s`≈2.6 and ours≈0.6. Out of scope by design.

---

## 6. The validation gauntlet (every candidate must pass — no exceptions)

1. **PIT / lookahead check** — compute the signal STRICTLY from data before the forward-return window; verify by *shifting the signal earlier* and confirming the IC doesn't collapse. *(The options pod's 2.23 Sharpe was a lookahead mirage caught exactly this way.)*
2. **Construction** — per-market/directional for cross-asset (the demean lesson); demean only for relative/rotation books.
3. **Net-of-cost** — realistic transaction cost + turnover; especially fatal for fast/high-turnover books (overnight died at 1.49bps breakeven).
4. **corr-to-ENSEMBLE, not corr-to-SPY** — the pod-orthogonality test (corr of the pod's *book* returns to the *ensemble book* returns). corr-to-SPY ≈ 0 for any MN book by construction and fooled the EXTENSION-3 benching.
5. **Split-half / anchor-block OOS + per-regime** — does it survive a held-out half and behave in crises? (Split-half caught the options decay.)
6. **`pod_admission` gate** — admit iff (corr-to-book ≤ 0.30) AND (standalone Sharpe > 0.20 OR crisis_hedge). A decorrelated money-loser is REJECTED (it dilutes); a weak crisis-hedge is admitted.
7. **Seal on FRESH anchors only** — write-once; the forward ledger (90d ~2026-10, 365d ~2027-07) is the sole performance arbiter. Nothing is a claim until anchors mature.

---

## 7. Build sequence (roadmap)

**Sprint 1 (now, $0):** COT positioning book (#1) — the highest-leverage single build. In parallel, the two cheapest deterministic macro books: credit-spread timing (#2) + rates curvature (#3). Each through the full gauntlet; admit what clears.

**Sprint 2 ($0):** breakeven-inflation (#4) + seasonality/calendar overlay (#5) + universe-breadth-at-scale for momentum/low-vol (#7). Cheap, mechanically-⟂ books.

**Sprint 3 (small free-backfill):** SEC-FTD crawl → short-interest crowdedness (#6); begin the FX foreign-rate panel backfill toward G10 carry (#9).

**Sprint 4 (spend decision):** if Sprints 1–3 land 4–6 admitted books and the forward ledger is corroborating, revisit the paid unlocks (Norgate futures carry #10, ORATS options skew #11) as justified spend — not before.

**Cadence:** each admitted book seals its own forward track + joins the multistrat at the next fresh anchor; `refresh_pod_instruments` keeps ETF prices fresh; the ledger arbitrates equal-capital vs mean-variance live.

---

## 8. Success metric & the honest ceiling

- **Target:** grow from 7 → **~15–20 genuinely-orthogonal books at ρ ≤ 0.1**, each PIT-clean and net-of-cost, weighted by incremental-correlation admission, biased toward new asset classes and crisis-hedges.
- **Expected outcome:** ensemble net Sharpe from ~1 toward **~1.8–2.4** — a real doubling — *confirmed by the forward ledger, not in-sample*.
- **Past ~20 orthogonal books, stop adding books** (diminishing returns are hard, not soft) and switch the lever to `s`: universe breadth and signal quality.
- **The moat is not out-Sharpe-ing the platforms** (we can't — that's execution infra). It's the two things a platform structurally can't show a client: a **verifiable, leak-proof calibration record** and **reasoning at breadth**. The fund book compounds quietly as proof-of-skill; being *right about what's real* (the discipline that killed the options pod) is the actual product.

---

## 9. Execution status (2026-07-28) + the SECOND lever

**Sprint 1-2 results — 1 admit, 5 rejected/blocked, and a sharpened map:**
- ✅ **COT positioning (book #8, `cot_positioning:v2`)** — the one clean $0 orthogonal admit (net 0.29, H1 0.28/H2 0.35, corr −0.166 to book). Worked *because* it's a new instrument + driver (positioning on futures).
- ❌ **credit-spread** (regime-dependent: H1 −0.05/H2 +0.57), **breakeven-inflation** (weak 0.07 + corr_book 0.35 re-bets the rates complex), **rates-curvature** (blocked: DGS5 missing), **seasonality** (real but decayed spread 0.13 + intra-month harness-incompatible), **momentum** (strong net 0.94 but corr_book 0.375 → REDUNDANT).
- **THE HARD-CONFIRMED LESSON: the equity-factor axis is CLOSED for pods.** Value/quality/momentum/forensic/rating-drift/insider/options-flow are all redundant-or-null as standalone books (they share the equity-factor block the QV leg carries). And the rates complex is crowded by carry_curve + futures. → New *books* require new instruments/data (COT ✓; curvature/short-interest/FX-carry pending backfills).

**This splits the program into TWO complementary levers** (both in the §1 math — ensemble ≈ √(Σsⁱ²)):
- **Lever 1 — BREADTH (√N / more decorrelated books).** §5 backlog. Now gated on new instruments/data: the spawned backfills (curvature/short-interest/FX-carry) + the salvage session + spend (Norgate/ORATS). COT deepening (below) is the one free breadth-adjacent move left.
- **Lever 2 — raise the equity-leg `s`.** Since the ensemble Sharpe is DOMINATED by the equity leg (√Σs², qv anchors it), improving that leg's own Sharpe raises the whole ceiling — and this is where the "redundant" equity signals (momentum) actually pay, as ENSEMBLE SEATS not pods.

**Lever-2 backlog (equity-leg enhancement — NOT breadth):**
1. **QVM — add momentum to the QV leg.** Momentum is redundant as a pod (corr_book 0.375) but strong standalone (net 0.94, cost-robust, 18% turnover). Its right home is a SEAT: blend into the deterministic equity leg (QV = quality0.5+value0.5 → QVM ≈ quality0.4+value0.35+momentum0.25, per `factor_blend.BLENDS['qvm']`). **MEASURE QVM vs QV** (standalone net Sharpe + OOS split-half + the multistrat with the better leg) and adopt QVM iff it beats QV net + out-of-sample. (Caveat: `factor_confirm` found QV-core best on winsorized semi-annual — momentum added turnover; re-test at monthly + net-of-cost.)
2. **Additional fundamental factors (research — SPAWNED session).** We currently use quality + value (+ momentum candidate). Research the other durable factor premia — GROWTH, low-RISK/low-vol/BAB, profitability, investment/asset-growth, size — for which are real + survivorship-free on the Sharadar panel, and whether each belongs as an equity-leg SEAT (raises `s`) or is redundant. Deliverable: a proposed enhanced equity-leg factor set + the seat-vs-redundant verdict per factor.

**Free breadth-adjacent move (Lever 1):**
3. **COT deepening.** The COT pod trades 14 priced futures but `cot_positioning` has 1,173 markets. Backfill ~15 more liquid futures (softs: SB/KC/CC/CT; ags: ZW/ZS/ZL/LE/HE; metals: PL/PA; FX: 6A/6C/6S/6M; rates: UB/ZQ) via yfinance → the COT book trades more of its markets → likely a stronger, more-robust admitted book (more breadth *within* the one win). $0, harness-clean.

**In-flight (spawned sessions):** (a) salvage credit/breakeven/curvature/seasonality [task_32bf17d9]; (b) targeted backfills DGS5 + SEC-FTD + FX foreign-rates [task_c6c5d556].
