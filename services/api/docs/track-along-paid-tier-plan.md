# Track-Along — Paid-Tier Plan (product, not a build)

**Status:** PLAN. Phase-1 surfaces are built and preview-verified (see `track-along-product-design.md` for the
full design; this doc is the tiering/packaging decision that sits on top of it).
**Context:** the whole product is in **free beta**. Nothing here blocks on legal/compliance review — the
compliance items are flagged as *future-launch gates*, not build blockers. This doc designs the product UX and
the free/paid boundary; a securities lawyer signs the 🚩 items off before any *public, billed* launch.
**Author:** Track-Along execution pass, 2026-07-29.

---

## 0. The one-sentence thesis

Track-Along sells **verifiability + replication, never performance**: the public surface gives you everything you
need to *trust* the sealed record for free; **Pro** ($19/mo, the existing tier) gives you what you need to
*replicate* it — current pod weights, the monthly rebalance diffs with reasoning, rebalance alerts, and the retail
ETF-proxy kit. It slots into the existing Pro tier with **zero new billing surface**.

Why this is the right monetization line: trust must be free (it's the moat and the honest posture — you should be
able to audit us without paying), and *current target weights* are the one genuinely rivalrous asset (giving them
away removes the reason to subscribe). The boundary is therefore **trust = free, replicate = paid** — which also
happens to sit on the safer side of the publisher-vs-adviser line (§4).

---

## 1. Where it fits in the existing product

Track-Along is **not a new tier and not a new billing SKU.** It is a **Pro perk**, gated by the machinery that
already exists:

| Concern | Existing mechanism | Track-Along usage |
|---|---|---|
| Server gate | `require_plan("pro")` (`core/user_scope.py`; demo JWTs bypass) | Every `/track-along/*` endpoint (built) |
| Client gate | `useAuth().planTier === "pro"` (`providers/AuthProvider.tsx`) | `/track-along` page renders locked view when the API says not-Pro |
| Show-don't-hide | `UpgradeGate` / inline locked previews (CLAUDE.md §Design Principle 6) | `TrackAlongTeaser` on the public page; `LockedView` on `/track-along` |
| Pricing page | `/pricing` (Starter free / Pro $19) | "Unlock with Pro" CTAs point here; add one Track-Along bullet to the Pro column |

**Decision (Open Question #3 in the design doc): Track-Along ships inside Pro ($19/mo), not as a standalone
add-on.** Rationale: it deepens the existing "second opinion for serious self-directed investors" wedge (a worked,
sealed example of documented conviction — the north-star ACC loop applied to a portfolio), and a separate SKU adds
billing complexity + a second paywall for a feature whose value is still *maturing*. Revisit a dedicated tier only
if Track-Along proves a strong *standalone* draw post-maturity (2027+).

---

## 2. The free/paid boundary (the load-bearing split)

**Rule: the public surface must be sufficient to _trust_ the record; the paid surface is what you need to
_replicate_ it.**

### 2.1 FREE (no login) — enough to TRUST

Everything that proves we're honest, built and live on `/methodology`:

- **The sealed record + maturity story** — the Ledger Wall (`GET /track-record/book`): every pod anchor, its
  status, its write-once commitment digest, its `committed_at`, and the ✅ tamper-check.
- **The two honesty guards, surfaced** (Part 1, the credibility spine):
  - *Forward vs backtest* — every anchor is badged `forward` / `backtest`; forward performance **excludes**
    backtest anchors entirely (the one settled book, a −6.04% anchor sealed 569 days late, is quarantined as a
    labeled backtest, never shown as a forward result).
  - *Current-LLM only* — dated-model (gpt-4o) arms are partitioned into an archival backtest area; only the
    current frontier LLM (`claude-opus-4-8`) + deterministic pods appear as the live record.
- **"Verify it yourself"** (`GET /track-record/anchor-rows`) — download the sealed prediction rows + a recipe, and
  the browser recomputes the SHA-256 to confirm it equals the committed digest. (Verified live: the browser
  reproduces `e008c176…` for the 2026-07-22 frontier anchor.)
- **The honest-labeling system** — PAPER, BACKTEST vs SEALED-FORWARD, maturity states, and the realistic-vs-
  optimistic **haircut table** (equity ~1.3→0.6 Sharpe; blended ~1.15–1.5→~1.0; DD −4%→size for −15%; beta ≈ 0 =
  diversification, not beating the S&P).
- **The pod roster** (names + one-line what-each-trades) and **benchmarks**.
- **The proxy's existence + one fidelity headline** — the teaser advertises the kit and discloses the fidelity gap
  publicly (honesty must be public), but not the current weights.

### 2.2 PAID (Pro) — enough to REPLICATE

Everything with ongoing labor + the one rivalrous asset, built behind `require_plan("pro")`:

- **Live pod weights** (`GET /track-along/book/{book_type}/positions`) — current target weights per pod.
- **The monthly rebalance diff** (`GET /track-along/book/{book_type}/rebalances`) — added / trimmed / removed /
  held, per name, with prev→new weights.
- **The reasoning behind each rebalance** — the `rebalance_notes` narrative (design Gap 3; deterministic diff is
  live now, the LLM synthesis is the next content build). *This is the actual thing we're selling: the why.*
- **The retail ETF-proxy kit** (`GET /track-along/proxy`) — the full Version-A sleeve→ETF portfolio (12 tickers) +
  its fidelity backtest (Sharpe 1.64 / vol 5.9% / maxDD −3.1% / **beta 0.32 / corr 0.73 to the S&P** over the
  honest 18-month window) + the sleeve-by-sleeve fidelity disclosure.
- **Rebalance notifications** (email/push, reuse `EVENT_NOTIFY_ENABLED`) — low-frequency (monthly) by design.
- **(Phase 2) Track-your-replication-vs-model** — strictly client-side/user-driven (§4).

### 2.3 The boundary in one line

> Free = *is this record honest?* (methodology + seals + guards + haircut). Paid = *how do I run it myself?*
> (weights + diffs + reasoning + proxy + alerts).

---

## 3. Packaging & value proposition

### 3.1 What we sell (and what we refuse to sell)

- **We sell:** an honest, auditable, *replicable* systematic process — "here is exactly what a disciplined
  multi-strat book holds, here is the timestamped proof we're not cherry-picking, here is how you'd approximate it
  yourself for the price of a few ETFs, and here is the fidelity gap in our own words."
- **We refuse to sell:** performance magnitude, alpha promises, "signals to trade on," managed accounts, or
  execution. The book is beta≈0 by design — the pitch is **diversification you can audit**, not beating the index.
  The moment we sound like we're selling alpha we pick a fight we lose (no live track record yet) and a regulatory
  posture we don't want.

### 3.2 The Pro pitch bullet (add to `/pricing`)

> **Track-Along** — Follow Dawo's sealed multi-strategy paper book: current pod weights, every monthly rebalance
> with the reasoning, and a retail ETF-proxy you can approximate yourself. Research, not advice.

### 3.3 Why a self-directed investor pays for it

It is the **north-star ACC loop applied to a whole book**: a worked, sealed example of *documented conviction* —
every pod is a thesis with a sealed prediction and a resolution date, and the monthly "here's what changed and why"
is the capture-and-revisit loop they're learning to run on their own names. It scratches the deepest retail pain
(making money decisions *alone*, with no trusted second opinion) at the portfolio level.

### 3.4 Honest expectation-setting (built into the UX, not the fine print)

The paid surface **claims no performance** today and says so plainly ("No performance is claimed until the sealed
ledger matures — first reads 2027"). The haircut table travels with every backtest number. The value proposition
for a 2026 subscriber is explicitly *the current book + the reasoning + the proxy + watching the seal prove out* —
not returns. This is both the honest truth and the durable differentiator.

---

## 4. Phased unlock as the ledger matures

The ledger is ~entirely unmatured today (first 90d reads ~2026-10, first 365d ~2027-07). The paid surface is
valuable *before* performance exists because it sells process; performance is a **content unlock**, not a build —
the code already refuses to show forward performance until anchors forward-settle.

| Phase | Window | What unlocks (paid) | Gated on |
|---|---|---|---|
| **1 — Process & Proof** *(now, built)* | 2026-Q3 | Positions + rebalance diffs + reasoning + proxy kit + alerts. **No performance.** | Nothing — ships today |
| **1.5 — Reasoning depth** | 2026-Q3→Q4 | `rebalance_notes` LLM narrative per name; notification wiring | Content build (one cheap monthly LLM call) |
| **2a — First live reads** | ~2026-10 (90d) | Early forward reads appear as anchors forward-settle; per-pod attribution begins | Ledger maturity (automatic — forward guard already enforces "settled forward only") |
| **2b — Live forward performance** | ~2027-07 (365d) | Book-level forward performance + benchmarks + calibration badge | ≥2 forward-settled anchors (`book_public_record` computes it) |
| **2c — Replication tracking** | 2027+ | User inputs their executed weights → their own tracking-error readout | 🚩 lawyer sign-off (see §5.3) |

**Guiding principle:** everything that sells *process and proof* is live now; everything that sells *performance*
waits for the ledger and arrives as a content flip, not a rebuild.

---

## 5. Compliance items — flagged as FUTURE-LAUNCH gates (not beta blockers)

> Free beta ≠ compliance-exempt. These are designed-in from day one so the product *stays on the safe side by
> construction*, and they are the checklist a securities lawyer clears before a **public, billed** launch. In beta
> they are UX/architecture commitments, not blockers. Full analysis: `track-along-product-design.md` §6.

1. **Uniform + broadcast (built).** One model, one proxy, one rebalance memo — the same bytes to every subscriber.
   No paid endpoint branches on the user's portfolio. This is the publisher's-exclusion posture, enforced in the
   API shape (endpoints serve *the model's* state, not *the user's* recommendation).
2. **Observational, never directive (built into copy).** "The model now holds / trimmed X because momentum flipped"
   — never "you should buy X." Load-bearing for the exclusion; enforced in the `rebalance_notes` generator and all
   UI copy.
3. 🚩 **Replication tracker (Phase 2c) must stay client-side/user-driven.** The user inputs and views *their own*
   comparison; Dawo shows the model + the arithmetic, never a personalized "you should buy X." A securities lawyer
   draws this line before the feature is built.
4. 🚩 **Conflict/position disclosure + the "disinterested" prong.** We publish our own book's record and the proxy
   names specific ETFs → prominent position/conflict disclosure (whether Dawo/principals hold or trade the named
   securities; no trading ahead of published changes). Lawyer confirms wording.
5. 🚩 **Hypothetical-performance presentation (antifraud, binds even a pure publisher).** Show the whole record
   (winners *and* losers — the write-once seals make dropping a loser publicly detectable), label paper/backtest
   unmistakably, net-of-realistic-cost, no survivorship/look-ahead. The Part-1 guards + honest-labeling system are
   the engineering of exactly this.
6. 🚩 **The chat surface is the sleeper risk.** In the Track-Along context, chat must explain the *model* and the
   *methodology*, and refuse "what should I do with my portfolio." Constrain or gate it out of this surface.
7. 🚩 **CFTC/NFA look** at the *published performance* of the futures/FX/commodity pods (the retail proxy already
   omits the direct-futures pods and uses '40-Act ETFs, keeping the *replicable* product on the securities side).

**Bottom line:** the product is architecturally defensible as a **publisher** — uniform, broadcast, general-
circulation research where users decide and self-execute. The two things that could collapse it — per-user
portfolio-aware output and misleading own-performance presentation — are both flagged and both engineered against
from day one.

---

## 6. Success metrics (tie back to the north star)

Track-Along is a *depth* play, so measure it on depth + activation, not vanity:

- **Trust-surface engagement (free):** methodology visits, "verify it yourself" recomputes run, proxy-teaser →
  pricing click-through.
- **Pro conversion attributable to Track-Along:** upgrades where the Track-Along teaser/`/track-along` was in the
  path.
- **Replication intent (paid):** proxy views, rebalance-diff opens, notification opt-ins.
- **ACC tie-in:** does watching a documented, sealed book raise the user's own **Authored-Conviction Coverage** —
  do Track-Along subscribers author more kept convictions on their own holdings? That is the real prize; the
  subscription is the near-term proxy for it.

**Anti-metrics (do not optimize):** trade frequency, "act on this," or any performance-led funnel — those betray
the whole posture.
