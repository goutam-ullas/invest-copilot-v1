# Product Tiers — Definitive Feature Map
_Owned by: Business (Role 05). Last updated: 2026-03-22._
_Read by: UX (to build upgrade gates), Backend (to enforce limits), Strategy (to review)._

---

## Tier Philosophy (2-Tier: Starter + Pro)

The free tier delivers **real daily value** — portfolio awareness, basic research, a few daily stock ideas, and AI chat with Alex. Users build a habit. The upgrade moment is when they want **depth and action**: full research signals, portfolio review with recommendations, new-money allocation, and unlimited access.

The upgrade wall sits between **awareness and action**:
- **Starter** = see what you own + basic research + limited ideas (genuinely useful)
- **Pro** = full intelligence suite: what to do, where to invest, deep research on every stock

---

## Three-Layer Architecture

| Layer | What it is | When |
|---|---|---|
| **Layer 1** | Portfolio intelligence for self-directed investors | Now |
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

| Feature | Starter | Investor |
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

| Feature | Starter | Investor |
|---|---|---|
| **Layer 1 — Portfolio Status** ("all clear" or "X items need attention") | ✓ | ✓ |
| **Layer 2 — Portfolio Events** (earnings upcoming, thesis changes, forensic flags, conviction shifts) | ✗ | ✓ |
| **Layer 3 — Market Context That Matters** (sector/macro moves that intersect with your exposure) | ✗ | ✓ |
| Morning pulse email (daily digest) | ✗ | ✓ (planned) |

### Stock Research (Supporting Layer)

| Feature | Starter | Investor |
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

### Coverage Universe (Deep Monitoring)

| Feature | Starter | Investor |
|---|---|---|
| Active coverage (deep monitoring) | ✗ | 5 stocks |
| Watching tier | ✗ | 20 stocks |
| Thesis versioning (living document) | ✗ | ✓ |
| Earnings preview + review | ✗ | ✓ |
| Catalyst tracking | ✗ | ✓ |
| Event monitor (8-K, material events) | ✗ | ✓ |

### Portfolio Analytics (Advanced)

| Feature | Starter | Investor |
|---|---|---|
| Performance vs benchmark (TWR/MWR) | ✗ | ✓ |
| Factor exposure (beta, size, value, momentum, quality) | ✗ | ✓ |
| Brinson attribution | ✗ | ✓ |
| Risk budget (conviction-weighted sizing) | ✗ | ✓ |
| Lot tracking (cost basis, P&L) | ✗ | ✓ |

### Chat

| Feature | Starter | Investor |
|---|---|---|
| Chat with Alex (AI advisor) | 5 messages/day | Unlimited |
| Portfolio-aware context | ✗ | ✓ |
| Chat history | Last 24h | Full history |

---

## Pro Tier (Contact Us)

Everything in Investor, plus:
- Unlimited active coverage stocks
- Unlimited broker connections
- Short book (short ideas)
- API access (1,000 calls/day)
- CSV export of research reports
- Priority support

Pro is contact-us only (no self-serve checkout). Designed for power users, semi-professionals, and small teams who need the Fund Manager path isn't ready yet.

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
| Chat messages / day | 10 | Unlimited |
| Stock research lookups / day | 5 (basic: verdict + 3 signals) | Unlimited (full 15-signal depth) |
| Top ideas visible | 3 of N | All |
| Daily insights | 1 preview + count | All |
| Active coverage stocks | 0 | 75 |
| Broker account connections | 1 | 3 |
| Screener results visible | Top 25 | Full 2,500+ |
| Investment goals | 2 | Unlimited |
| Portfolio review | Count + blurred | Full detail + actions |
| New money allocator | Blurred | Full recommendations |
| Action queue | Badge count | Full interactive list |
| Factor exposure + attribution | Blurred | Full |
| Deep research (forensic, DCF, debate) | No | Yes |
| CSV export | No | Yes |

---

## Upgrade Triggers (Must Be Implemented in UX)

These are the moments where Starter users see what they're missing. Each trigger shows the value, not a hard wall.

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
**When**: Free user sends their 5th chat message in a day
**Message**: "You've used your 5 free messages for today. Investor gives you unlimited portfolio-aware conversations with Alex."
**CTA**: "Unlock unlimited chat →"

### Trigger 7: Deep Research
**When**: Starter user views a stock and tries to access full signals, scenarios, or forward model
**What they see**: Basic verdict + thesis visible; deep signals, scenarios, forensic detail blurred
**Message**: "Get the full picture — 15 quantitative signals, bear/base/bull scenarios, forensic checks, and SEC evidence for every stock."
**CTA**: "Start 14-day free trial →"

---

## Trial & Billing

- **Investor**: 14-day full-access trial (no credit card required)
- **Pro**: No trial (contact-sales, custom pricing)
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

---

## Key Design Decisions

### Why Portfolio Review is paid, not free
The free tier answers "What do I own?" — that's enough to hook users. When they see concentration flags and think "what should I do about this?", that's the upgrade moment. Giving away the full review + actions would eliminate the primary conversion trigger.

### Why Daily Pulse Layer 1 is free
Layer 1 ("all clear" / "needs attention") is the anxiety reducer that drives daily engagement. A user who checks daily and sees green is a user who trusts the product. When they want to know *why* something needs attention or *what* market events affect them, that's Layers 2+3 → Investor.

### Why Forward Model + Debate Agent moved from Pro to Investor
The old tiers reserved these for Pro ($79/mo). But these features support portfolio decisions about holdings — they're not power-user extras. Including them in Investor ($19/mo) makes the tier more compelling and eliminates the awkward middle tier. Pro is now contact-us for teams/API.

### Why Pro is contact-us only
Three self-serve tiers is one too many for a startup. Two tiers (free + paid) with a contact-us enterprise path is simpler to message, simpler to build, and avoids the "which paid plan?" decision paralysis. The Fund Manager tier eventually replaces Pro for professional users.
