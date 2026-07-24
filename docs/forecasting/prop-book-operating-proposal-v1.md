# Prop-Book Bootstrap — Operating Proposal v1 (A1)

**Status: PROPOSAL. Nothing here executes a trade or moves money.** This document proposes how a small
own-capital book *would* operate. Every position is a target weight produced by `book_construction`; a **human**
places any real order. There is no order routing, no broker integration, no auto-trading anywhere in this layer.

## Why a prop book (the role it plays)

The alpha-research program's deployable object — the equal-weight 5-seat ensemble (`forward_ledger.ensemble_scores`)
— is validated **in-sample only** (2024-25). The performance-selling paths (hedge fund / SMA / signal feed) need a
**live track record**, which does not exist yet (first forward-ledger reads: 90d ~2026-10, 365d ~2027-07). A small
own-capital ("prop") book is the cheapest way to **manufacture that record** and to align incentives
(eat-your-own-cooking). It is a bootstrap, not the business.

## Honest asset reality (the frame for every decision below)

- The edge is **MODEST and single-regime-unproven**. Realistic live Sharpe plausibly **0.3–0.6**, optimistic up to
  ~2 — only the forward ledger resolves which. Do not size or market as if the optimistic case is real.
- The edge is strongest in **under-covered mid-caps ($1–15B) = LOW capacity**. This argues **FOR a small, nimble
  book and AGAINST large AUM.** Capacity binds around $1–5B for the market-neutral construction; an own-capital book
  (five to seven figures) sits far below that, where market impact is negligible.
- The ensemble **contains** the QV+momentum spine (2 of its 5 seats). The book only earns its keep if the 3 alpha
  seats (forward-analytical, uncertainty, street) add a **net, risk-adjusted increment over the spine** — which the
  forward ledger, not any in-sample backtest, will decide.

## Universe

`easy_games` — the under-covered mid-cap $1–15B invertible cohort (`easy_games_universe.cohort`), intersected with
the names that have a sealed ensemble snapshot in `signal_forward_ledger`. ~48 names/anchor today (one arm), growing
as monthly snapshots accrue and (optionally, later) as snapshot breadth is expanded.

## Book shapes → the fund suite (as built)

The two base construction shapes are:

- **L/S market-neutral** — the honest **validation** shape. Sector-neutral, dollar-neutral, gross 1. Matches the
  frozen spine's construction, isolates the signal from market beta, the clean "is there alpha" read. Needs shorting.
- **Long-only tilt** — the shape to **run own capital.** No borrow/short infra, simplest to execute manually;
  carries market beta.

These are now realized as a **4-fund STYLE/RISK suite + a combined capstone** (`fund_specs.FUNDS` →
`forward_ledger.fund_scores` → `book_construction.book_weights`; each stored under its own free-text `book_type`
label, tracked in parallel on `paper_book_positions`):
`neutral_ls` (L/S, all 5 seats — the market-neutral validation/diversifier), `balanced_lo` (long-only, all seats),
`growth_lo` (long-only, momentum+forward seats), `defensive_lo` (long-only, QV seat + Layer-A overlay), and
`combined` (the multi-strat capstone — equal-capital pod aggregation of `neutral_ls` + `balanced_lo`). The monthly
cadence persists and seals all of them (`run_monthly_forward_book.py` loops `fund_specs.FUNDS` + `persist_combined_book`).

**Recommendation for own capital: run the LONG-ONLY funds; keep `neutral_ls` + `combined` as paper/validation tracks.**

## Position sizing & risk limits (all env-gated, `book_construction`)

| Limit | Default | Rationale |
|---|---|---|
| Per-name cap | 5% (`BOOK_NAME_CAP`) | No single mid-cap idea dominates; idiosyncratic-risk control |
| Per-sector cap (long-only) | 25% (`BOOK_SECTOR_CAP`) | Avoid a sector bet swamping the stock-selection signal |
| Turnover budget / rebalance | 35% one-way (`BOOK_TURNOVER_BUDGET`) | Cap trading cost + slippage; trade only part-way toward target |
| Capacity/liquidity tilt | 0.5 (`BOOK_CAPACITY_FRAC`) | Lean weight toward more-liquid names (edge is low-capacity) |
| Score winsorization | 2% (`BOOK_SCORE_WINSOR`) | Mid-cap fat tails must not dominate the book |

The L/S book inherits the spine's **credit-crisis guard** posture (Layer-A macro tilt down-weighted when credit
spreads blow out) at the portfolio-oversight level — a manual risk-off overlay, not an automated trade.

## Cadence

Monthly, matching the ledger snapshot cadence (the prod scheduler is OFF — this runs as a local scheduled task,
not a Fly cron). Each month: sealed ensemble snapshot → `persist_book_snapshot` (target weights) → a human
reviews and, for the own-capital book, places orders → next month, `settle_book` fills realized returns as
anchors mature.

**Automated:** `scripts/monthly_forward_book_run.sh --go` (cost-guarded; both arms, ~150 names, ~$40/run) is
wired to a monthly scheduled task (`dawo-monthly-prop-book`, the 22nd at 09:00 local, first fire 2026-08-22). It
persists snapshots + books + settles; a human still reviews before deploying any real capital. **Dependency:**
the Claude-Opus frontier arm needs Anthropic API credits (found exhausted 2026-07-24) — top up or that arm
no-ops. **Durability:** the schedule points at the code path; keep the A1 branch merged/available or it can't run.

## Execution — who does what

1. **Machine**: computes ensemble scores, constructs the book (weights + caps + turnover + capacity), persists the
   sealed target weights + a SHA-256 commitment digest (auditable, outcome-excluded).
2. **Human**: reviews the target book, decides whether to deploy real capital, and **places every order manually**
   through their own broker. The code never sees credentials and never routes an order.
3. **Machine**: settles realized returns at the horizon; `book_public_record` reports the sealed → matured →
   settled progression, making **no performance claim** until ≥2 anchors settle.

## How it feeds the track record

`paper_book_positions` is the book-level analog of `signal_forward_ledger`: sealed weights per (anchor, arm, book
type), leak-proof by construction (the 365d return is unrealized at seal time), each anchor committed via
`_book_anchor_digest`. As anchors mature, `book_public_record` accrues an auditable, honest performance record that
underpins any future fund/SMA/signal-feed claim — the E1 credibility spine, extended from signals to a book.

## What this is NOT

- Not trading infrastructure. No orders, no broker, no money movement — ever.
- Not a performance claim. Every in-sample number (including the construction backtest below) is explicitly
  labeled non-publishable; the sealed forward ledger is the sole arbiter.
- Not a large-AUM product. The mid-cap capacity ceiling is a hard constraint the sizing respects.

## Construction backtest (in-sample soundness only — NOT performance)

`python -m app.evals.book_backtest` on the cutoff-clean gpt-4o grid (2024-25, easy_games). This tests only that the
construction layer translates the ensemble score into a deployable book without manufacturing phantom Sharpe, and
reports the alpha-seat increment over the spine with an anchor-block bootstrap CI + MDE (heavily overlapping → wide).

### Results (run 2026-07-24, cutoff-clean gpt-4o, 19 monthly anchors 2024-25, 454 name-anchors, ~24 names/anchor)

Pooled in-sample score IC: **ensemble 0.174** vs **spine (QV+momentum) 0.103** — the alpha seats add IC in-sample.

| Book (net 10bps) | Sharpe | maxDD | avg turnover |
|---|---|---|---|
| L/S ensemble | 0.57 | −0.23 | 0.36 |
| L/S spine | 0.57 | −0.18 | 0.35 |
| Long-only ensemble | 0.21 | −0.60 | 0.31 |
| Long-only spine | 0.18 | −0.59 | 0.27 |

Capacity (L/S ensemble, sqrt market-impact): Sharpe **0.76 @ $50M → 0.71 @ $250M → 0.61 @ $1B → 0.37 @ $5B →
0.06 @ $25B**. The edge decays with AUM and is ~gone by $25B — the mid-cap capacity ceiling, quantified.

**Alpha-seat increment (ensemble − spine, net 10bps), anchor-block bootstrap:**
- L/S: Δreturn **−0.012** (95% CI [−0.045, +0.020], frac>0 0.25, MDE 0.055) — **within noise** (even slightly
  negative; on the L/S book the alpha seats do not beat the spine in-sample).
- Long-only: Δreturn **+0.007** (95% CI [−0.001, +0.016], frac>0 0.92, MDE 0.015) — **suggestive-positive but
  inside the MDE** at n=19 overlapping anchors.

**Reading (honest):** the construction layer is SOUND — it converts the cross-sectional ensemble score into a
deployable, net-of-cost, capacity-aware book (~0.57 L/S Sharpe at modest AUM) without manufacturing phantom
Sharpe, and it reproduces the known mid-cap capacity decay. The pooled IC lift of the alpha seats (0.174 vs
0.103) does **NOT** resolve into a distinguishable portfolio-level increment over the spine at this n — expected,
given in-sample + single-regime + heavily-overlapping anchors. **This is not evidence against the alpha; it is
the reason the forward ledger exists.** The sealed live book (`paper_book_positions`) is the arbiter (90d
~2026-10, 365d ~2027-07). Sizing/marketing must assume the modest end of the range until then.

