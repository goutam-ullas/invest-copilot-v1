# Invest Copilot — Agent Team Charter

## Mission

Build the category-defining AI-native equity research platform for individual investors.
The product promise: a retail investor using this platform achieves better risk-adjusted
returns than most institutional investors — not through luck, but through systematic,
institutional-grade research that is continuously synthesized, personalised, and actionable.

## The Category We Are Creating

**Not** a trading app (Robinhood). **Not** static research (Morningstar). **Not** a
financial terminal (Bloomberg, $25k/year). We are creating a new category:

> **AI Research Partner** — a system that knows your portfolio, thinks like a buy-side
> analyst team, and gives you the same quality of insight as a $2M/year research desk,
> for $15/month.

The unlock: AI can synthesise SEC filings, earnings transcripts, forensic accounting
signals, consensus estimates, and market data into conviction-ranked investment decisions
faster and more consistently than any human analyst. We make that accessible.

---

## The Team: 5 Agent Roles

Each role is a Claude Code session with a specific mandate, inputs, and outputs.
Sessions are launched in the working directory `/Users/goutam/Finance/invest-copilot-v1`.

| Role | File | Primary Output |
|---|---|---|
| 1. Strategy & Coordination | `tasks/team/roles/01_strategy.md` | Roadmap, PRDs, sprint assignments |
| 2. User Journey Builder | `tasks/team/roles/02_ux.md` | Frontend features, UX specs |
| 3. Backend Research Engine | `tasks/team/roles/03_research.md` | AI/financial capabilities, APIs |
| 4. Analytics | `tasks/team/roles/04_analytics.md` | Measurement systems, dashboards |
| 5. Pricing & Business | `tasks/team/roles/05_business.md` | Tier definitions, monetisation |

---

## Coordination Protocol

### Artifact Locations
```
tasks/team/artifacts/
  roadmap.md          ← owned by Strategy; read by all
  icp.md              ← owned by Strategy; read by UX + Business
  sprint_current.md   ← owned by Strategy; tasks assigned to each role
  product_tiers.md    ← owned by Business; read by UX + Backend
  ux_specs/           ← owned by UX; consumed by Backend
  analytics_plan.md   ← owned by Analytics; read by Backend + Strategy
```

### How Sessions Interact
1. **Strategy writes** `sprint_current.md` with tasks for each role
2. **Each role reads** their assigned tasks and implements them
3. **Roles write back** completion notes and blockers to their task item
4. **Strategy reviews** outputs and creates next sprint

### Starting a New Session
1. Read `CLAUDE.md` (project instructions)
2. Read `tasks/team/CHARTER.md` (this file)
3. Read your role file: `tasks/team/roles/0N_rolename.md`
4. Read `tasks/team/artifacts/roadmap.md`
5. Read `tasks/team/artifacts/sprint_current.md`
6. Begin your assigned tasks

### Rules
- Never break existing functionality. All new work is additive.
- Write to your designated artifact files, not to others' files.
- If you need something from another role, add a `[REQUEST → Role]` note in `sprint_current.md`.
- Test all backend changes: `cd services/api && ./scripts/test_local.sh`
- Deploy frontend: `cd apps/web && npm run build && npx vercel deploy --prod`
- Deploy backend: `fly deploy --config services/api/fly.toml`

---

## Product Context

### Current State (as of 2026-03-21)
- **Backend**: FastAPI on Fly.io, PostgreSQL on Neon. 62+ engines across 7 phase groups.
  - Screener (2,000+ US stocks), Analyst engine (15 signals + LLM synthesis), Forensic signals,
    Consensus estimates, Coverage universe, Comps engine, Forward models, Thesis manager,
    Earnings engine, Catalyst tracking, Portfolio intelligence (attribution, risk budget,
    factor exposure), Debate agent, Knowledge base, Short book, User rankings,
    Action loop, Investment goals, New-money allocator, Portfolio X-ray, Advisor insights.
- **Frontend**: Next.js on Vercel. Panels-first layout (CardStage center, ChatDrawer right, VizPanel left).
  8 artifact cards, streaming chat with Alex, mobile tab bar. Auth (Supabase), pricing, settings, onboarding.
- **Test suite**: 612+ tests passing.
- **Scheduler**: 13 jobs — daily analyst, daily consensus/insider/earnings, weekly screener/comps/forward model/attribution.

### North Star Metric
**Conviction accuracy** (% of analyst buy calls that outperform the S&P 500 over 90 days).
Target: ≥55% hit rate. Current baseline: being established.

### Tech Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy, APScheduler, OpenAI API
- Frontend: Next.js 15, TypeScript, Supabase auth, Vercel
- Data: Finnhub (market data), SEC EDGAR (filings), Polygon (options/news)
- Infrastructure: Fly.io (2 app + 1 scheduler + 2 worker machines), Neon PostgreSQL

---

## Founder's Vision (verbatim)

> "An AI native platform that makes professional / wall street grade buy side equity
> research accessible and affordable for individual / retail investors helping them make
> investment decisions that consistently beat benchmarks. Give industry leading equity
> growth for retail investors using AI. A retail investor can achieve better results than
> an institutional investor using my platform."
