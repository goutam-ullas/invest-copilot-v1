# Onyx

AI-native equity research platform. Talk to Alex, your personal research analyst. Get institutional-grade stock analysis grounded in SEC filings, market data, and 15 quantitative signals — delivered through conversation.

---

## Vision

Invert the traditional investment dashboard. Instead of tabs, charts, and buttons, the primary interface is a conversation with Alex (the AI advisor). Rich visualizations — stock research cards, portfolio summaries, daily briefs — render as artifact cards alongside the chat, like Claude's artifact panel.

```
┌─────────────────────────────────────┐
│ AppShell                            │
│ ┌──────────────┬──────────────────┐ │
│ │ Chat         │ Artifact Panel   │ │
│ │ (primary)    │ (contextual)     │ │
│ │              │                  │ │
│ │ Messages     │ StockResearch    │ │
│ │ + input      │ PortfolioSummary │ │
│ │              │ DailyBrief       │ │
│ └──────────────┴──────────────────┘ │
└─────────────────────────────────────┘
```

**Core loop**: Sign up → upload portfolio → Alex analyzes holdings → daily updates → interactive research on any stock.

---

## Stack

| Layer | Tech | Location |
|---|---|---|
| Backend | FastAPI, Python 3.12, SQLAlchemy | `services/api/` |
| Frontend | Next.js 14, React, TypeScript, Tailwind | `apps/web/` |
| Database | Neon Postgres (prod), SQLite (tests) | Fly.io secrets |
| LLM | Claude / GPT via API | analyst.py, advisor.py |
| Infra | Fly.io (API + workers), Vercel (frontend) | fly.toml |

---

## Quick Start

```bash
# Backend
cd services/api && source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Frontend
cd apps/web && npm run dev

# Tests (477 passing)
cd services/api && ./scripts/test_local.sh
```

---

## Documentation

| File | Purpose |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | System design, engine topology, data flow, signal pipeline |
| [ROADMAP.md](ROADMAP.md) | Current priorities and what's next |
| [OPS_GUIDE.md](OPS_GUIDE.md) | Deployment, secrets, scheduler jobs, incidents |
| [USER_GUIDE.md](USER_GUIDE.md) | End-user experience guide |
| [CLAUDE.md](CLAUDE.md) | Developer guide — engine/migration/test patterns, coding conventions |

---

## What's Built

**Backend (complete)**: 62+ engines across 7 phases. 15 signals per stock. Debate agent, knowledge base, forward models, forensic signals, earnings engine, catalyst tracking, portfolio intelligence. Full analyst pipeline with structured LLM output (bull/bear cases, scenario triggers, monitoring, why-now catalysts).

**Frontend (in progress)**: Transitioning from monolithic dashboard to chat-first architecture with artifact cards.

---

## Disclosures

Research software, not personalized financial advice. Signals combine deterministic SEC/XBRL fundamentals with LLM-synthesized narrative evidence. Price targets are scenario ranges, not guarantees. For informational purposes only.
