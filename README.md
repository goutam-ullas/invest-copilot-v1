# Dawo — The intelligent client layer for advised wealth

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Dawo is open source under the MIT License. See [CONTRIBUTING.md](CONTRIBUTING.md)
for contribution guidance and [OPEN_SOURCE_READINESS.md](OPEN_SOURCE_READINESS.md)
for the public release review checklist. The license covers project-authored
materials; third-party data, services, and assets remain subject to their own
terms.

Portfolio intelligence for people who invest with a wealth manager but still want to understand the evidence, ask better questions, and preserve what was agreed. Dawo connects the whole portfolio, company research, proposals, decisions, and follow-ups in one client-owned workspace.

## Vision

A client-owned companion for advised and hybrid investors with $100K-$5M invested. It ranks the portfolio priorities worth discussing, lets the client verify the evidence, prepares the next review, records its outcome, and monitors the conditions and commitments that follow.

Long-term: a shared review layer where clients and trusted advisers collaborate around the same sourced evidence without giving up clear ownership, permissions, or accountability.

## Core User Problems

1. I do not fully understand what I own across managers, brokers, retirement plans, funds, and employer equity.
2. I do not know which portfolio issues are important enough to raise in my next review.
3. I need to verify the evidence behind an insight or adviser proposal before I act.
4. I forget why a decision was made, what alternatives were considered, and who promised the next step.
5. Between meetings, I need material changes and due commitments, not another noisy market feed.

## Product Principles

1. **Portfolio-specific, not generic.** Every output is grounded in the user's actual holdings, not boilerplate advice.
2. **Utility first, AI second.** The value is the insight, not the technology. AI is the engine, not the product.
3. **Numerically trustworthy.** All numbers come from verifiable sources (SEC XBRL, market data). No hallucinated figures.
4. **Explainable by default.** Every research view includes: why flagged, why it matters, consequences of a path, assumptions used, and where uncertainty exists.
5. **Reduce cognitive load.** One summary, 3-5 findings, 1-3 research paths. Plain English. No dashboard bloat.
6. **Surface only what is decision-relevant.** Don't show data for data's sake. If it doesn't change a decision, omit it.
7. **Prefer simplification over sophistication.** A clear sourced read beats a comprehensive dashboard.
8. **Prefer contribution guidance over forced selling.** When portfolio issues can be fixed by directing new money, prefer that over triggering taxable sales.
9. **Prefer "nothing material to examine" over forced research paths.** Most days, the right answer is "everything is fine." Say so.
10. **Show tradeoffs, not certainty theater.** Every action has a cost. Show it.

## Trust Requirements

**Must include**: transparent calculations, visible portfolio context, research reasoning, acknowledgment of uncertainty, clear distinction between insight and advice, clear rationale for examined paths vs non-action.

**Must avoid**: generic recommendations, unsupported claims, hallucinated numbers, overconfident language, opaque scoring, unnecessary complexity, constant noisy alerts.

## Competitive Position

**We are not building**: another broker dashboard, another overlap checker, another generic AI wrapper, a robo-advisor.

**We are building**: investment research that shows its work for concentrated taxable portfolios — exposure, market-implied assumptions, driver evidence, scenario math, and tax-cost maps.

## What's Built

### Portfolio Intelligence (the core product)
- **Portfolio Look-Through**: ETF/fund decomposition, true exposure by company/sector/geography/theme, overlap detection, false diversification flagging, HHI concentration scoring
- **Risk & Concentration Detection**: Hidden concentration (e.g., AAPL at 6% direct + 3% via VTI), sector overexposure, drift from target allocation, forensic quality flags (Beneish M-score, Piotroski F-score)
- **New-Money Allocator**: Contribution-first research paths by asset class/sector (not stock picks). Goal-aware bond carve-out. Impact-weighted allocation with rationale, tradeoffs, and assumptions per path
- **Action Engine**: Priority-ranked research paths (max 5), contribution-first before sell-based. Includes "nothing material to examine" / "leave as is" states. Broker sync auto-detects executed trades
- **Daily Pulse**: Three layers — (1) Portfolio status: "all clear" or "X items need attention" (anxiety reducer, always present), (2) Portfolio-relevant events: earnings for held stocks, thesis changes, forensic flags, goal progress (threshold-triggered), (3) Market context that matters: sector/macro moves that intersect with user's actual exposure (filtered, not a news feed)
- **Explanation Layer**: Every attention item includes: why flagged, why it matters, what a path changes, what stays at risk, assumptions, uncertainty level, tradeoff

### Research Engine (supporting layer)
- **7-phase pipeline**: SEC XBRL filings + market data → screener (2,000+ stocks) → analyst (15 signals + LLM synthesis + debate agent) → structured research output
- **Data Foundation**: Consensus estimates, forensic signals, insider activity (SEC Form 4)
- **Symbol Lifecycle**: Unified INDEXED→TRACKED→COVERED→DEEP_COVERED with plan-aware limits, auto-synced on portfolio changes
- **Coverage + Comps**: Peer comps with model-implied value ranges
- **Forward Model + Thesis**: 3-scenario DCF, living thesis with evidence tracking
- **Earnings + Events**: Pre/post-earnings analysis, SEC filing catalyst extraction, EDGAR event monitor
- **Portfolio Analytics**: Factor exposure, risk budget, Brinson attribution
- **Debate Agent**: Structured bull/bear/adjudicator for active coverage stocks

### Frontend (panels-first)
- **Layout**: CopilotPanel (left, resizable) + Content Zone (center, 1fr) + ActionsPanel (right, collapsible)
- **Screens**: Portfolio, Analysis (AnalysisTerminal), Research — hash-routed
- **SlideOver modals**: Stock Research, HoldingDetail, BrokerConnect, GoalForm
- **Chat**: Ask Dawo copilot panel (left) for AI-powered portfolio conversations
- **Auth**: Supabase, 2-tier pricing (Starter / Pro $19/mo)
- **Upgrade UX**: "Show don't hide" — all Pro content visible as blurred/locked with upgrade CTAs

## Tech Stack

| Layer | Stack |
|---|---|
| Backend API | Python 3.12, FastAPI, SQLAlchemy, APScheduler |
| Database | Neon PostgreSQL (prod), SQLite (tests) |
| LLM | Claude Sonnet 4 (primary — Lead Analyst, 13 tools) + Claude Haiku (extraction engines) + OpenAI (fallback) |
| Data Sources | SEC EDGAR (filings, XBRL — Item 1A, Item 7 MD&A, Item 1 Business), FMP Ultimate (estimates, ratings, fundamentals, segmentation, transcripts), Polygon (daily + 15-min intraday price), Finnhub (fallback + earnings calendar) |
| Frontend | Next.js 15, TypeScript, React |
| Auth | Supabase |
| Hosting | Fly.io (API + scheduler + workers), Vercel (web) |
| CI | GitHub Actions (148 test files, ~1,950 tests, auto-deploy) |

## Quick Start

```bash
# Backend (from services/api/)
source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Tests (148 test files, ~1,950 tests)
./scripts/test_local.sh                         # full suite
./scripts/test_local.sh tests/test_X.py -v      # single file

# Frontend (from apps/web/)
npm run dev
```

## Documentation

| Doc | Purpose |
|---|---|
| [CLAUDE.md](CLAUDE.md) | Developer guide — coding patterns, engine/migration/test templates |
| [ARCHITECTURE.md](ARCHITECTURE.md) | System architecture, engine pipeline, data flow |
| [ROADMAP.md](ROADMAP.md) | Completed sprints and upcoming work |
| [OPS_GUIDE.md](OPS_GUIDE.md) | Production operations, deployment, monitoring |
| [USER_GUIDE.md](USER_GUIDE.md) | End-user experience guide |

## Non-Goals

- Stock picks as the core product (research supports portfolio decisions, not standalone)
- Buy/sell price targets as primary output
- Broad AI advisor / open-ended chatbot as the main product
- Full financial planning
- Trading automation
- Social/community features
- Daily news / market recap product
- Alert spam

## Success Metric

User says: "This helped me understand something important about my portfolio, the price, and what a change would cost before I decide."

**Behavioral signals**: User identifies a non-obvious portfolio insight, understands why it matters, can explain back the evidence and tradeoff, and says the product simplified a real decision.

## Disclosures

Dawo is portfolio analysis software. It is not a registered investment advisor and does not provide personalized financial advice. All analysis is for informational purposes only. Past performance does not guarantee future results.
