# Onyx — AI Equity Research Platform

AI-native equity research for individual investors. Institutional-grade stock analysis grounded in SEC filings, market data, and 15 quantitative signals — accessible through an intuitive panels-first interface with conversational AI support.

## Vision

Give individual investors the same caliber of equity research that institutional desks get — deep, structured, transparent — powered by AI and grounded in real data. Long-term: a two-sided platform where individual investors and boutique fund managers both use the same research engine.

## Product Principles

1. **Panels first, chat second.** All core functionality is accessible through UI cards (portfolio, research, briefs). Chat supports everything but is the power-user path, not the primary one.
2. **Transparent, not black-box.** Every recommendation shows its reasoning: bull/bear cases, conviction level, evidence grade, scenario analysis. Users can challenge and debate.
3. **Research quality over speed.** 15 independent signals per stock, forensic accounting checks, consensus estimates, forward models. No shortcuts.
4. **Additive architecture.** New engines, signals, and cards are additive. Nothing is removed or broken when extending. All features gated by env vars with safe defaults.
5. **Guardrails everywhere.** Not financial advice. Disclaimers on every card. No automated execution.

## What's Built

### Backend (62+ engines, 612+ tests)
- **7-phase research pipeline**: SEC XBRL filings + market data → screener (2,000+ stocks) → analyst (15 signals + LLM synthesis + debate agent) → user-scoped recommendations
- **Phase 1 — Data Foundation**: Consensus estimates (Finnhub), forensic signals (Beneish M-score, Piotroski F-score), insider activity (SEC Form 4)
- **Phase 2 — Coverage + Comps**: 3-tier coverage universe (active_coverage / watching / discovery), peer comps with regression fair value
- **Phase 3 — Forward Model + Thesis**: 3-scenario DCF (bull/base/bear), living thesis with conviction tracking and versioning
- **Phase 4 — Earnings Engine**: Pre-earnings preview, post-earnings review, thesis update triggers
- **Phase 5 — Catalysts + Events**: SEC filing catalyst extraction, EDGAR event monitor (15-min poll)
- **Phase 6 — Portfolio Intelligence**: Factor exposure (beta, size, value, momentum, quality), risk budget (conviction-weighted sizing), Brinson attribution
- **Phase 7 — Agent Evolution**: Structured debate agent (bull/bear/adjudicator), knowledge base (per-company memory), short book (forensic-driven short candidates)
- **User-scoped engines**: Screener rankings per user methodology, investment goals, action queue, portfolio X-ray (sector/geography/theme), new-money allocator
- **Advisor**: Streaming chat (SSE) with Alex persona, portfolio context injection, keyword → artifact detection

### Frontend (live, panels-first)
- **Layout**: CardStage (center) + ChatDrawer (right, collapsible) + VizPanel (left nav)
- **8 artifact cards**: Portfolio Summary, Stock Research, Daily Brief, Portfolio Review, Contribution, Goals, Action Queue, Broker Connect
- **Mobile**: Full-width cards + bottom tab bar (Portfolio / Brief / Review / Chat)
- **Auth**: Supabase, tiered plans (Starter / Investor / Fund Manager)

## Tech Stack

| Layer | Stack |
|---|---|
| Backend API | Python 3.12, FastAPI, SQLAlchemy, APScheduler |
| Database | Neon PostgreSQL (prod), SQLite (tests) |
| LLM | Claude (Anthropic) + GPT-4o (OpenAI) |
| Data Sources | SEC EDGAR (filings), Finnhub (estimates, insider), Polygon (options) |
| Frontend | Next.js 15, TypeScript, React |
| Auth | Supabase |
| Hosting | Fly.io (API + scheduler + workers), Vercel (web) |
| CI | GitHub Actions (612+ tests, auto-deploy) |

## Quick Start

```bash
# Backend (from services/api/)
source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Tests (612+ passing)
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

## Disclosures

Onyx is research software. It is not a registered investment advisor and does not provide personalized financial advice. All research is for informational purposes only. Past performance does not guarantee future results.
