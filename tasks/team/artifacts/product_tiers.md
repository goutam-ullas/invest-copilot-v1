# Product Tiers — Definitive Feature Map
_Owned by: Business (Role 05). Last updated: 2026-03-14._
_Read by: UX (to build upgrade gates), Backend (to enforce limits), Strategy (to review)._

---

## Three-Layer Architecture

| Layer | What it is | When |
|---|---|---|
| **Layer 1** | Research tool for individuals + fund managers as power users | Now |
| **Layer 2** | Fund Manager OS: team seats, client portfolios, white-label reports | H2 (6–12 months) |
| **Layer 3** | Investment network: fund managers raise from investors on-platform | H4 (18+ months, needs regulatory framework first) |

---

## Summary

| Plan | Price | Annual | Target user | Layer |
|---|---|---|---|---|
| **Starter** | Free | Free | Curious retail investor — discovery phase | 1 |
| **Investor** | $29/mo | $23/mo (~20% off) | Active self-directed investor with a real portfolio | 1 |
| **Pro** | $79/mo | $63/mo (~20% off) | Power user, semi-professional, high-conviction investor | 1 |
| **Fund Manager** | $299/mo | $239/mo (~20% off) | Boutique fund manager, emerging RIA, 20–50 client accounts | 2 |
| **Fund Manager — Scale** | $599/mo | $479/mo (~20% off) | Growing RIA, 20-seat team, 100+ client portfolios | 2 |

---

## Feature-to-Tier Map

### Research & Analysis

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| Stock screener (top ideas) | ✓ Top 20 only | ✓ Full list | ✓ Full list |
| Personalised screener rankings | ✗ | ✓ | ✓ |
| Analyst conviction score | ✓ View score | ✓ Full detail | ✓ Full detail |
| Analyst thesis summary | ✓ 1 paragraph | ✓ Full thesis | ✓ Full thesis |
| Key signals (forensic, insider, momentum) | ✓ 3 signals | ✓ All signals | ✓ All signals |
| Forensic health check (Beneish, Piotroski) | ✓ Summary only | ✓ Full detail | ✓ Full detail |
| Consensus estimates (EPS, revenue) | ✗ | ✓ | ✓ |
| Forward model (DCF, 3-scenario) | ✗ | ✗ | ✓ |
| Debate agent (bull vs bear) | ✗ | ✗ | ✓ |
| Comps analysis (peer multiples) | ✗ | ✓ | ✓ |
| Short book (short ideas) | ✗ | ✗ | ✓ |

### Portfolio

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| Portfolio connect (broker OAuth) | 1 account | 3 accounts | Unlimited |
| CSV portfolio upload | ✓ | ✓ | ✓ |
| Holdings enrichment (alignment, conviction) | ✓ Basic | ✓ Full | ✓ Full |
| Trade plan (rebalance suggestions) | ✗ | ✓ | ✓ |
| Factor exposure analysis | ✗ | ✓ | ✓ |
| Brinson attribution | ✗ | ✓ | ✓ |
| Risk budget | ✗ | ✓ | ✓ |
| Performance vs benchmark | ✗ | ✓ | ✓ |
| Lot tracking (cost basis, P&L) | ✗ | ✓ | ✓ |

### Coverage Universe (Deep Monitoring)

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| Active coverage (deep monitoring) | ✗ | 5 stocks | Unlimited |
| Watching tier | ✗ | 20 stocks | Unlimited |
| Thesis versioning (living document) | ✗ | ✓ | ✓ |
| Earnings preview (AI brief before earnings) | ✗ | ✓ | ✓ |
| Earnings review (post-earnings thesis update) | ✗ | ✓ | ✓ |
| Catalyst tracking | ✗ | ✓ | ✓ |
| Event monitor (8-K, material events) | ✗ | ✓ | ✓ |

### Analyst Chat

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| Analyst chat (AI assistant) | 5 messages/day | Unlimited | Unlimited |
| Context-aware (knows your portfolio) | ✗ | ✓ | ✓ |
| Chat history | Last 24h | Full history | Full history |

### Notifications & Alerts

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| Morning brief (daily email digest) | ✗ | ✓ | ✓ |
| Earnings countdown alert (3d before) | ✗ | ✓ | ✓ |
| Thesis update notification | ✗ | ✓ | ✓ |
| Price alert (custom threshold) | ✗ | ✗ | ✓ |

### Power / API

| Feature | Starter | Investor | Pro |
|---|---|---|---|
| API access (programmatic) | ✗ | ✗ | ✓ (future) |
| CSV export of research reports | ✗ | ✗ | ✓ (future) |
| Watchlist sharing | ✗ | ✗ | ✓ (future) |
| Priority support | ✗ | Email | Priority email |

---

## Fund Manager Tiers (Layer 2 — H2)

_These tiers share all Pro research features and add multi-portfolio, team, and client-facing capabilities._

### Fund Manager ($299/mo) — "The Analyst Desk"

**Research**: Everything in Pro (forward models, debate agent, short book, API access)

**Team**:
- 5 analyst seats (each with full Pro access)
- Shared coverage universe across team
- Shared watchlist and thesis library

**Client Portfolios**:
- Manage up to 50 client portfolios (each enriched independently)
- Portfolio dashboard: all clients scored by conviction alignment, one view
- Per-client trade plan and factor exposure
- Per-client one-page PDF summary (exportable, firm-branded)

**White-Label**:
- Research reports with firm name + logo
- Client-facing portfolio health summary (no Onyx branding)

**Support**: Dedicated onboarding call + priority support channel

---

### Fund Manager Scale ($599/mo) — "The Research Firm"

**Everything in Fund Manager, plus**:
- 20 analyst seats
- 200 client portfolios
- Custom sector model weights (tune the screener for your strategy)
- Compliance audit trail (timestamped decisions, exportable for FCA/SEC record-keeping)
- Multi-strategy support: separate model portfolios per strategy (long-only, long/short, sector)
- Verified Fund badge: public profile showing strategy, track record, thesis examples
  (read-only — no capital raising until Layer 3 is live)

**Support**: Dedicated account manager + SLA

---

### Fund Manager Feature Comparison

| Feature | Fund Manager | Fund Manager Scale |
|---|---|---|
| Analyst seats | 5 | 20 |
| Client portfolios | 50 | 200 |
| White-label reports | ✓ | ✓ |
| Client PDF exports | ✓ | ✓ |
| Shared coverage universe | ✓ | ✓ |
| Custom screener weights | ✗ | ✓ |
| Compliance audit trail | ✗ | ✓ |
| Multi-strategy support | ✗ | ✓ |
| Verified Fund badge | ✗ | ✓ |
| Dedicated account manager | ✗ | ✓ |

---

## Hard Limits by Tier

| Limit | Starter | Investor | Pro | Fund Mgr | Fund Mgr Scale |
|---|---|---|---|---|---|
| Analyst chat messages / day | 5 | Unlimited | Unlimited | Unlimited | Unlimited |
| Active coverage stocks | 0 | 5 | Unlimited | Unlimited | Unlimited |
| Watching tier stocks | 0 | 20 | Unlimited | Unlimited | Unlimited |
| Broker account connections | 1 | 3 | Unlimited | Unlimited | Unlimited |
| Screener results visible | Top 20 | Full | Full | Full | Full |
| API calls / day | 0 | 0 | 1,000 | 5,000 | 20,000 |
| Analyst seats | 1 | 1 | 1 | 5 | 20 |
| Client portfolios | 0 | 0 | 0 | 50 | 200 |

---

## Upgrade Triggers (Must Be Implemented in UX)

These are the 4 moments where Starter users must see a smooth, value-led upgrade prompt.
Do NOT show a hard wall — show them what they're missing and why it matters.

### Trigger 1: Active Coverage
**When**: User tries to add a stock to "Active Coverage" (deep monitoring)
**Message**: "Active coverage gives you a living thesis, earnings previews, and thesis update alerts for this stock. Available on Investor."
**CTA**: "Start 14-day free trial →"

### Trigger 2: Forward Model
**When**: User clicks to see "Forward Model" or "3-scenario DCF"
**Message**: "See how this stock performs across bull, base, and bear scenarios. Get the intrinsic value range and what would need to be true for each outcome."
**CTA**: "Upgrade to Pro →"

### Trigger 3: Debate Agent
**When**: User tries to access "Debate" tab in stock panel
**Message**: "The debate agent runs a structured bull-vs-bear argument for every thesis. It surfaces the strongest counterargument to your conviction."
**CTA**: "Upgrade to Pro →"

### Trigger 4: Chat Limit
**When**: Free user sends their 5th chat message in a day
**Message**: "You've used your 5 free messages for today. Investor plan gives you unlimited analyst chat — get answers whenever you need them."
**CTA**: "Unlock unlimited chat →"

### Trigger 5: Trade Plan
**When**: Starter user views Portfolio tab and trade plan is empty
**Message**: "Your trade plan tells you exactly what to buy, sell, or trim — sized to your portfolio and aligned with analyst conviction. Investor plan unlocks it."
**CTA**: "Start 14-day free trial →"

---

## Trial & Billing

- **Investor**: 14-day full-access trial (no credit card required — pending Stripe setup)
- **Pro**: No trial (premium tier — direct billing)
- **Fund Manager**: 14-day trial; onboarding call included in trial period
- **Fund Manager Scale**: No trial — requires sales call; quoted annually
- **Annual discount**: ~20% (monthly × 10 = annual price; users pay for 10 months, get 12)
- **Cancellation**: Downgrade to Starter at end of billing period; data preserved for 90 days
- **Fund Manager data**: Client portfolios preserved for 180 days after cancellation (compliance)

---

## What Is NOT in Any Tier (Non-Goals)

- Technical analysis / chart patterns / price alerts based on technicals
- Crypto analysis
- Automated trade execution
- Social features (tips sharing, following other users)
- Generic financial news feed
- Options trading tools

---

## Planned Future Features (Not Yet Committed to a Tier)

### Individual Tiers (Layer 1)
| Feature | Likely Tier | ETA |
|---|---|---|
| Morning brief email | Investor | H2 |
| Earnings countdown alert | Investor | H2 |
| Thesis update push notification | Investor | H2 |
| API access | Pro | H3 |
| CSV research export | Pro | H3 |
| Watchlist sharing | Pro | H3 |

### Fund Manager Tiers (Layer 2)
| Feature | Likely Tier | ETA |
|---|---|---|
| Team seats + shared coverage | Fund Manager | H2 |
| Client portfolio dashboard | Fund Manager | H2 |
| White-label PDF reports | Fund Manager | H2 |
| Compliance audit trail | Fund Mgr Scale | H3 |
| Verified Fund public profile | Fund Mgr Scale | H3 |
| Multi-strategy model portfolios | Fund Mgr Scale | H3 |

### Investment Network (Layer 3 — needs regulatory clearance first)
| Feature | Notes | ETA |
|---|---|---|
| Investor → Fund commitment flow | FCA/SEC authorisation required | H4 |
| AUM-based platform fee | Revenue share on raised capital | H4 |
| Fund performance public track record | Audited, not self-reported | H4 |
