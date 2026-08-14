# Dawo — Portfolio Intelligence for Self-Directed Investors

Portfolio intelligence and new-money allocation for busy DIY investors. Shows what you actually own, flags what needs attention, and helps you allocate new money more intelligently — grounded in SEC filings, market data, and quantitative signals.

## Vision

A decision layer for self-directed investors who manage their own investments, want to stay in control, and need help understanding their portfolio and deciding where new money should go. Not a broker dashboard, not a robo-advisor, not a generic AI wrapper — a tool that helps users know what matters and what to do next.

The next product extension is **Dawo Strategy Lab**: a bounded, portfolio-aware research environment where users can define an investing process, examine its portfolio consequences and failure modes, and build a sealed forward record. It is a decision-quality lab, not an alpha promise, open-ended backtester, trading system, or strategy marketplace. The [adversarial review](docs/product/strategy_lab_adversarial_review.md) and [product plan](docs/product/strategy_lab_plan.md) define the boundaries.

Long-term: a two-sided platform where individual investors and boutique fund managers both use the same portfolio intelligence engine.

## Core User Problems

1. I do not fully understand what I actually own across funds and stocks.
2. I am not sure if I am unintentionally concentrated or overlapping positions.
3. I do not know if my portfolio needs action now.
4. I do not know where to put new money without making my portfolio worse.
5. I check my portfolio too often and struggle to separate noise from what actually matters.

## Product Principles

1. **Portfolio-specific, not generic.** Every output is grounded in the user's actual holdings, not boilerplate advice.
2. **Utility first, AI second.** The value is the insight, not the technology. AI is the engine, not the product.
3. **Numerically trustworthy.** All numbers come from verifiable sources (SEC XBRL, market data). No hallucinated figures.
4. **Explainable by default.** Every recommendation includes: why flagged, why it matters, consequences of acting vs not, assumptions used, and where uncertainty exists.
5. **Reduce cognitive load.** One summary, 3-5 findings, 1-3 actions. Plain English. No dashboard bloat.
6. **Surface only what is decision-relevant.** Don't show data for data's sake. If it doesn't change a decision, omit it.
7. **Prefer simplification over sophistication.** A clear recommendation beats a comprehensive dashboard.
8. **Prefer contribution guidance over forced selling.** When portfolio issues can be fixed by directing new money, prefer that over triggering taxable sales.
9. **Prefer "no action needed" over forced recommendations.** Most days, the right answer is "everything is fine." Say so.
10. **Show tradeoffs, not certainty theater.** Every action has a cost. Show it.

## Trust Requirements

**Must include**: transparent calculations, visible portfolio context, recommendation reasoning, acknowledgment of uncertainty, clear distinction between insight and advice, clear rationale for action vs non-action.

**Must avoid**: generic recommendations, unsupported claims, hallucinated numbers, overconfident language, opaque scoring, unnecessary complexity, constant noisy alerts.

## Competitive Position

**We are not building**: another broker dashboard, another overlap checker, another generic AI wrapper, a robo-advisor.

**We are building**: a decision layer for self-directed investors — portfolio intelligence plus new-money allocation. A product that helps users know what matters and what to do next.

## What's Built

### Portfolio Intelligence (the core product)
- **Portfolio Look-Through**: ETF/fund decomposition, true exposure by company/sector/geography/theme, overlap detection, false diversification flagging, HHI concentration scoring
- **Risk & Concentration Detection**: Hidden concentration (e.g., AAPL at 6% direct + 3% via VTI), sector overexposure, drift from target allocation, forensic quality flags (Beneish M-score, Piotroski F-score)
- **New-Money Allocator**: Contribution-first recommendations by asset class/sector (not stock picks). Goal-aware bond carve-out. Impact-weighted allocation with rationale, tradeoffs, and assumptions per suggestion
- **Action Engine**: Priority-ranked actions (max 5), contribution-first before sell-based. Includes "no action needed" / "leave as is" states. Broker sync auto-detects executed trades
- **Daily Pulse**: Three layers — (1) Portfolio status: "all clear" or "X items need attention" (anxiety reducer, always present), (2) Portfolio-relevant events: earnings for held stocks, thesis changes, forensic flags, goal progress (threshold-triggered), (3) Market context that matters: sector/macro moves that intersect with user's actual exposure (filtered, not a news feed)
- **Explanation Layer**: Every attention item includes: why flagged, why it matters, if-you-act, if-you-don't, assumptions, uncertainty level, tradeoff

### Research Engine (supporting layer)
- **7-phase pipeline**: SEC XBRL filings + market data → screener (2,000+ stocks) → analyst (15 signals + LLM synthesis + debate agent) → structured research output
- **Data Foundation**: Consensus estimates, forensic signals, insider activity (SEC Form 4)
- **Symbol Lifecycle**: Unified INDEXED→TRACKED→COVERED→DEEP_COVERED with plan-aware limits, auto-synced on portfolio changes
- **Coverage + Comps**: Peer comps with regression fair value
- **Forward Model + Thesis**: 3-scenario DCF, living thesis with conviction tracking
- **Earnings + Events**: Pre/post-earnings analysis, SEC filing catalyst extraction, EDGAR event monitor
- **Portfolio Analytics**: Factor exposure, risk budget, Brinson attribution
- **Debate Agent**: Structured bull/bear/adjudicator for active coverage stocks

### Analysis Workbench (Strategy Lab foundation)
- **Portfolio Strategy**: Diagnose, size, source, construct, and monitor against current holdings
- **Risk Analysis**: Stress tests, Monte Carlo ranges, factor/correlation views, and historical replay with counterfactual overlays
- **Research Workspaces**: Persistent, inspectable projects for questions, evidence, and decisions
- **Forward Discipline**: Paper target weights and research records are observational, never trade execution or individualized performance promises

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
| Data Sources | SEC EDGAR (filings, XBRL — Item 1A, Item 7 MD&A, Item 1 Business), FMP (estimates, ratings, fundamentals, **revenue segmentation**), Polygon (daily + 15-min intraday price), Finnhub (fallback + earnings calendar), API Ninjas (earnings transcripts, Developer tier) |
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
| [docs/product/strategy_lab_plan.md](docs/product/strategy_lab_plan.md) | Strategy Lab product and delivery plan |

## Non-Goals

- Stock picks as the core product (research supports portfolio decisions, not standalone)
- Buy/sell price targets as primary output
- Broad AI advisor / open-ended chatbot as the main product
- Full financial planning
- Trading automation
- Social/community features
- Daily news / market recap product
- Alert spam
- Open-ended code backtesting, public strategy leaderboards, and copy/follow features

## Success Metric

User says: "This helped me understand something important about my portfolio and decide what to do with my next money."

**Behavioral signals**: User identifies a non-obvious portfolio insight, understands why it matters, agrees with the contribution direction, can explain back the recommended action, says the product simplified a real decision.

## Disclosures

Dawo is portfolio analysis software. It is not a registered investment advisor and does not provide personalized financial advice. Strategy simulations and replays are hypothetical, depend on stated assumptions, and do not represent actual performance. All analysis is for informational purposes only. Past performance does not guarantee future results.
