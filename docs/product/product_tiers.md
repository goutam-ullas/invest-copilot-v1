# Product Tiers — Definitive Feature Map
_Owned by: Business (Role 05). Last updated: 2026-04-04._
_Read by: UX (to build upgrade gates), Backend (to enforce limits), Strategy (to review)._

---

## Tier Philosophy (2-Tier: Starter + Pro)

The free tier delivers **real daily value** — portfolio awareness, basic research, a few daily stock ideas, and AI chat with Dawo. Users build a habit. The upgrade moment is when they want **depth and action**: full research signals, portfolio review with recommendations, new-money allocation, and unlimited access.

The upgrade wall sits between **awareness and action**:
- **Starter** = see what you own + basic research + limited ideas (genuinely useful)
- **Pro** = full intelligence suite: what to do, where to invest, deep research on every stock

---

## Three-Layer Architecture

| Layer | What it is | When |
|---|---|---|
| **Layer 1** | Portfolio intelligence plus a gated Strategy Lab for self-directed investors | Now; Strategy Lab demand-gated |
| **Layer 2** | Fund Manager OS: team seats, client portfolios, white-label reports | H2 (6–12 months) |
| **Layer 3** | Investment network: fund managers raise from investors on-platform | H4 (18+ months, needs regulatory framework first) |

---

## Summary

| Plan | Price | Annual | Target user |
|---|---|---|---|
| **Starter** | Free | Free | DIY investor who wants to understand what they own + basic research |
| **Pro** | $19/mo | $15/mo ($180/yr) | Self-directed investor who wants full portfolio intelligence + deep research |

---

## Feature-to-Tier Map

### Portfolio Intelligence (Core Product)

| Feature | Starter | Pro |
|---|---|---|
| Portfolio upload (CSV) | ✓ | ✓ |
| Broker connection (Plaid / Schwab OAuth) | 1 account | 3 accounts |
| **Portfolio Summary** (holdings, P&L, sector breakdown) | ✓ | ✓ |
| Basic concentration flags (HHI, top holding %) | ✓ | ✓ |
| **Full Portfolio X-Ray** (ETF see-through, geography, themes, overlap, hidden concentration) | ✗ | ✓ |
| **Portfolio Review** (attention items, severity/urgency, explanation layer, if-act/if-don't) | ✗ | ✓ |
| **New-Money Allocator** (where contributions should go, rationale, tradeoffs, impact preview) | ✗ | ✓ |
| **Action Queue** (prioritized actions, Done/Skip tracking, broker sync auto-detection) | ✗ | ✓ |
| **Investment Goals** (goal tracking, bond carve-out, progress alerts) | ✗ | ✓ |
| Target allocation model (set desired allocation, drift detection) | ✗ | ✓ (planned) |

### Daily Pulse

| Feature | Starter | Pro |
|---|---|---|
| **Layer 1 — Portfolio Status** ("all clear" or "X items need attention") | ✓ | ✓ |
| **Layer 2 — Portfolio Events** (earnings upcoming, thesis changes, forensic flags, conviction shifts) | ✗ | ✓ |
| **Layer 3 — Market Context That Matters** (sector/macro moves that intersect with your exposure) | ✗ | ✓ |
| Morning pulse email (daily digest) | ✗ | ✓ (planned) |

### Stock Research (Supporting Layer)

| Feature | Starter | Pro |
|---|---|---|
| Stock research (verdict + 1-paragraph thesis) | ✓ | ✓ Full detail |
| Conviction score | ✓ View score | ✓ Full breakdown |
| Key signals (forensic, insider, momentum) | 3 signals | All 15 signals |
| Forensic health check (Beneish, Piotroski) | Summary only | Full detail |
| Consensus estimates (EPS, revenue) | ✗ | ✓ |
| Scenarios (bear/base/bull with price targets) | ✗ | ✓ |
| Forward model (3-scenario DCF) | ✗ | ✓ |
| Debate agent (structured bull vs bear) | ✗ | ✓ |
| Comps analysis (peer multiples, regression) | ✗ | ✓ |
| Screener (top ideas) | Top 20 | Full list |
| Personalised screener rankings | ✗ | ✓ |

### Symbol Lifecycle (Coverage Depth)

| Feature | Starter | Pro |
|---|---|---|
| DEEP_COVERED (thesis, forward model, debate, catalysts) | Top 1 by weight (auto) | All ≥ 2% + up to 75 pinned |
| COVERED (LLM verdict, consensus, forensic) | Top 5 by weight | All holdings |
| TRACKED (basic metrics, no LLM) | 10 ideas | 30 ideas + watchlist |
| INDEXED (price + profile only) | Unlimited | Unlimited |
| Deep coverage column in portfolio | Lock icons (visible, upgrade CTA) | Toggle on/off per holding |
| Thesis versioning (living document) | ✗ | ✓ |
| Earnings preview + review | ✗ | ✓ |
| Catalyst tracking | ✗ | ✓ |
| Event monitor (8-K, material events) | ✗ | ✓ |

### Portfolio Analytics (Advanced)

| Feature | Starter | Pro |
|---|---|---|
| Performance vs benchmark (TWR/MWR) | ✗ | ✓ |
| Factor exposure (beta, size, value, momentum, quality) | ✗ | ✓ |
| Brinson attribution | ✗ | ✓ |
| Risk budget (conviction-weighted sizing) | ✗ | ✓ |
| Lot tracking (cost basis, P&L) | ✗ | ✓ |

### Strategy Lab (Gated Product Bet)

Strategy Lab is included in Pro only after the private-beta evidence and compliance gates pass. It is a bounded, portfolio-aware research workflow, not an open-ended backtesting or trading product.

| Feature | Starter | Pro |
|---|---|---|
| Guided strategy question and profile | Example / teaser | ✓ |
| Portfolio-fit audit (overlap, concentration, factor and sector impact) | Preview | ✓ |
| Stress tests, historical replay, and baseline comparison | Preview | ✓, quota-controlled |
| Structured rule templates and limited variants | ✗ | ✓, quota-controlled |
| Evidence state, assumptions, data sources, and failure modes | Summary | Full |
| Immutable experiment history and reproducible run manifest | ✗ | ✓ |
| Private forward paper track | ✗ | Invite-only during beta; ✓ after launch gate |
| Arbitrary code, live execution, public leaderboard, copy/follow | ✗ | Not offered |

### Chat

| Feature | Starter | Pro |
|---|---|---|
| Chat with Dawo (AI advisor) | 5 messages/day | Unlimited |
| Portfolio-aware context | ✗ | ✓ |
| Chat history | Last 24h | Full history |

---

## Enterprise / Power User Add-Ons (Contact Us)

Everything in Pro, plus:
- Unlimited pinned DEEP_COVERED symbols (beyond 75)
- Unlimited broker connections
- Short book (short ideas)
- API access (1,000 calls/day)
- CSV export of research reports
- Priority support

Contact-us only (no self-serve checkout). Designed for power users and semi-professionals. The Fund Manager tier eventually replaces this for professional users.

---

## Fund Manager Tiers (Layer 2 — H2)

_These tiers include all Pro features and add multi-portfolio, team, and client-facing capabilities._

### Fund Manager ($299/mo) — "The Portfolio Desk"

**Portfolio Intelligence**: Everything in Pro
**Team**: 5 seats, shared coverage universe, shared thesis library
**Client Portfolios**: Up to 50 client portfolios (each with independent X-ray, review, actions)
**White-Label**: Reports with firm branding, client-facing portfolio health summary
**Support**: Dedicated onboarding call + priority channel

### Fund Manager Scale ($599/mo) — "The Research Firm"

Everything in Fund Manager, plus:
- 20 seats, 200 client portfolios
- Custom screener weights
- Compliance audit trail
- Multi-strategy model portfolios
- Verified Fund public profile

---

## Hard Limits by Tier

| Limit | Starter | Pro |
|---|---|---|
| Chat messages / day | 3 | Unlimited |
| Stock research lookups / day | 1 (basic: verdict + 3 signals) | Unlimited (full 15-signal depth) |
| Top ideas visible | 3 (+ count of hidden with upgrade CTA) | All with conviction |
| Daily insights / alerts | Count overlay + "Upgrade to view" CTA | All |
| DEEP_COVERED symbols | 1 (top by weight, auto) | All ≥ 2% + 75 pinned |
| COVERED symbols | 5 (top by weight) | All holdings |
| TRACKED symbols | 10 ideas | 30 + watchlist |
| Broker account connections | 1 | 3 |
| Screener results visible | Top 25 | Full 2,500+ |
| Investment goals | 2 | Unlimited |
| Portfolio review | Blurred preview + upgrade CTA | Full detail + actions |
| New money allocator | Blurred preview + upgrade CTA | Full recommendations |
| Action queue | Blurred preview + upgrade CTA | Full interactive list |
| Factor exposure + attribution | Blurred preview + upgrade CTA | Full |
| Deep research (forensic, DCF, debate) | "Available on Pro plan" nudge | Yes |
| Deep coverage column | Lock icons + upgrade tooltip | Toggle on/off |
| CSV export | No | Yes |

---

## Upgrade Triggers (Implemented — "Show Don't Hide")

These are the moments where Starter users see what they're missing. Each trigger shows a blurred/locked preview with an upgrade CTA — never a hard wall or completely hidden content.

### Trigger 1: Portfolio Review
**When**: Starter user opens Portfolio Review card (or clicks "What needs attention?")
**What they see**: Blurred preview of attention items + actions
**Message**: "See what needs attention in your portfolio — with clear explanations of why it matters and what to do about it."
**CTA**: "Start 14-day free trial →"

### Trigger 2: New-Money Allocator
**When**: Starter user opens Contribution card (or asks "Where should I invest $X?")
**What they see**: Blurred allocation suggestions
**Message**: "Get personalized allocation recommendations based on your actual portfolio — with rationale, tradeoffs, and impact preview for each suggestion."
**CTA**: "Start 14-day free trial →"

### Trigger 3: Full X-Ray (Overlap + Hidden Concentration)
**When**: Starter user sees basic concentration flags and clicks for more detail
**What they see**: Basic sector weights visible; overlap detection, hidden concentration, ETF see-through blurred
**Message**: "See through your ETFs to find hidden concentration and overlapping positions. Your portfolio might be less diversified than it looks."
**CTA**: "Start 14-day free trial →"

### Trigger 4: Action Queue
**When**: Starter user tries to open Action Queue
**Message**: "Track recommended actions, mark them done, and let broker sync auto-detect when you've acted. Never lose track of what your portfolio needs."
**CTA**: "Start 14-day free trial →"

### Trigger 5: Daily Pulse (Layers 2+3)
**When**: Starter user sees Layer 1 ("all clear" or "needs attention") and taps for more
**Message**: "Get portfolio-specific alerts — earnings for your holdings, thesis changes, forensic flags, and market moves that affect your actual exposure."
**CTA**: "Start 14-day free trial →"

### Trigger 6: Chat Limit
**When**: Free user sends their 3rd chat message in a day
**Message**: "You've used your 3 free messages for today. Pro gives you unlimited portfolio-aware conversations with Dawo."
**CTA**: "Unlock unlimited chat →"

### Trigger 7: Deep Research
**When**: Starter user views a stock and tries to expand deep sections (comps, insider, forward model, thesis)
**What they see**: Section expands but shows "Available on Pro plan" with trial CTA instead of data (backend returns 403, frontend detects and renders upgrade nudge)
**Message**: "Available on Pro plan"
**CTA**: "Start 14-day free trial →"

### Trigger 8: Deep Coverage Column
**When**: Starter user sees lock icons in the DC column of Portfolio Summary
**What they see**: Every holding row has a dashed lock icon in the DC column (always visible, not hidden)
**Tooltip**: "Upgrade to Pro for deep coverage — daily thesis updates, forward models, and catalyst tracking"
**Click**: Navigates to /pricing

### Trigger 9: Research Coverage Slots
**When**: Starter user views Research screen header
**What they see**: "X/Y analyzed · Upgrade for coverage slots" (instead of hidden slot count)
**CTA**: Link to /pricing

---

## Trial & Billing

- **Pro**: 14-day full-access trial (no credit card required)
- **Fund Manager**: 14-day trial; onboarding call included
- **Fund Manager Scale**: No trial — sales call required; quoted annually
- **Annual discount**: ~20% (pay for 10 months, get 12)
- **Cancellation**: Downgrade to Starter at end of billing period; data preserved for 90 days
- **Fund Manager data**: Client portfolios preserved for 180 days (compliance)

---

## What Is NOT in Any Tier (Non-Goals)

- Stock picks as the core product (research supports portfolio decisions)
- Buy/sell price targets as primary output
- Technical analysis / chart patterns
- Crypto analysis
- Automated trade execution
- Social features (tips sharing, following other users)
- Generic financial news feed / market recap
- Alert spam
- Options trading tools
- Open-ended code backtesting, public strategy performance rankings, and copy/follow features

---

## Key Design Decisions

### Why Portfolio Review is paid, not free
The free tier answers "What do I own?" — that's enough to hook users. When they see concentration flags and think "what should I do about this?", that's the upgrade moment. But instead of completely hiding the review, Starter users see a blurred preview — they know exactly what they're missing.

### Why Daily Pulse Layer 1 is free
Layer 1 ("all clear" / "needs attention") is the anxiety reducer that drives daily engagement. A user who checks daily and sees green is a user who trusts the product. When they want to know *why* something needs attention, they see the alert count with "Upgrade to view →" — not a blank wall.

### Why "Show Don't Hide" everywhere
Never completely hide Pro-only content from Starter users. Blurred previews, lock icons, and upgrade CTAs convert better than empty space. Users who see what they're missing are more likely to upgrade than users who don't know a feature exists. This applies to: alerts, ideas, deep coverage column, deep research sections, forensic checks, and all UpgradeGate-protected content.

### Why Forward Model + Debate Agent are in Pro
These features support portfolio decisions about holdings — they're not power-user extras. Including them at $19/mo makes the tier more compelling. The Fund Manager tier ($299/mo) eventually serves professional users who need multi-portfolio + team features.

### Why Strategy Lab starts inside Pro

The product risk is not a lack of knobs; it is false confidence. Strategy Lab begins as a gated Pro workflow so Dawo can validate repeat use, evidence comprehension, compute economics, and compliance with the existing subscription before inventing a higher-priced tier. A higher price is justified only by proven recurring workflow value or team/audit needs, not by more backtest runs.

### Why 2 tiers, not 3
Two tiers (free + paid) with a contact-us enterprise path is simpler to message, simpler to build, and avoids the "which paid plan?" decision paralysis. The Fund Manager tier eventually replaces the enterprise path for professional users.
