# Dawo — Claude Code Guide

## Canonical Repository

**`project_owner-ullas/invest-copilot-v1`** is the single source of truth. All work happens here.
The `dawo` GitHub repo is stale/archived — all code (including regulatory compliance) was recovered into invest-copilot-v1 as of 2026-03-30. Do not push to or pull from the `dawo` remote.

## Permissions

All bash commands are pre-approved. Run tests, builds, deploys, and any other shell commands without asking for permission.

## Git Worktree Merge Safety (CRITICAL)

Worktrees carry stale file copies. Merging without care has caused **multiple production regressions** (e.g., AnalysisTerminal.tsx lost 376 lines of critical code). Follow these rules **every time** you merge a worktree branch into main:

1. **Push main to GitHub first** — `git push origin main` creates a recovery point
2. **Only stage files you actually changed** — never `git add .` in a worktree; stale copies of untouched files will silently overwrite newer versions on main
3. **Rebase onto main before merging** — `git rebase main` in the worktree surfaces conflicts early instead of silent overwrites
4. **After merge, check for regressions** — `git diff <pre-merge>..HEAD --stat` and flag any file that shrank significantly (shrinking = likely regression)
5. **Never deploy without verifying the diff** — review what changed before running `vercel --prod`

## Project Overview

**Dawo** is an AI-powered portfolio intelligence platform. FastAPI backend (Python 3.12) + Next.js frontend.
Backend lives in `services/api/`. Frontend lives in `apps/web/`.

**Backend**: 90 engines, 80 migrations, 77 test files. Demand-driven data pipeline with ~95% institutional signal coverage. SEC filings + FMP estimates + Polygon price history → screener → analyst (valuation, forensic, technical, sell-side, sentiment + LLM synthesis + debate agent) → user recommendations.

**Frontend**: Screen-based layout with hash routing (`#`, `#strategy`, `#research`). Three screens: Portfolio, Analysis, Research. Ask Dawo (AI copilot) is a resizable left panel. ActionsPanel (recommendations, simulations) is a collapsible right panel.

```
┌─────────────────────────────────────────────────────────────────┐
│  TopNav: Dawo [PRO]  Portfolio | Analysis | Research   Goal Import Connect │
├───────────────┬─────────────────────────────┬───────────────────┤
│ CopilotPanel  │      Content Zone (1fr)     │   ActionsPanel    │
│ (resizable,   │  ┌───────────────────────┐  │   (collapsible,   │
│  280-700px)   │  │  PortfolioScreen      │  │    collapsed by   │
│  Ask Dawo     │  │  AnalysisTerminal     │  │    default)       │
│  chat + quick │  │  ResearchScreen       │  │   Recommend,      │
│  actions      │  └───────────────────────┘  │   Simulate, Screen│
├───────────────┴─────────────────────────────┴───────────────────┤
│  SlideOver (modal): Research | HoldingDetail | BrokerConnect | GoalForm  │
│  CsvUploadModal (top-level modal for CSV import)                         │
└──────────────────────────────────────────────────────────────────┘
```

---

## Design Principles

1. **Demand-driven data**: Only fetch/analyze symbols users actually hold or research. Never waste API calls on random screener symbols.
2. **Freshness-aware**: Check data age before API calls. If fresh enough → skip. Pipeline orchestrator runs every 15 min with symbol lifecycle priority tiers (DEEP_COVERED → COVERED → TRACKED → INDEXED).
3. **Additive only**: Never remove existing logic. All new code paths guarded by env vars defaulting to safe/disabled state.
4. **Fail gracefully**: All engines return `{"ok": bool, ...}`, never raise. All per-symbol fetches return `dict | None`, never raise.
5. **Two-tier pricing**: Starter (free) gets real value to convert. Pro ($19/mo) is truly differentiated with unlimited research, risk analytics, and portfolio intelligence.
6. **Show, don't hide**: Never completely hide Pro-only content from Starter users. Show locked/blurred previews with upgrade CTAs so users see what they're missing. Use UpgradeGate (blur+modal) for larger sections, inline upgrade boxes for smaller ones.

---

## Architecture: Data Flow

```
External Sources (FMP, Polygon, SEC EDGAR, Finnhub)
        │
        ▼
Symbol Lifecycle + Pipeline Orchestrator (every 15 min)
  ├── DEEP_COVERED: top holdings by weight + pinned → daily + deep 3-day
  ├── COVERED:      all portfolio holdings → daily refresh
  ├── TRACKED:      watchlist + ideas → 3-day refresh
  └── INDEXED:      screened universe → weekly refresh
        │
        ▼
Data Tables (consensus, price, technical, ratings, sentiment)
        │
        ▼
Analyst Pipeline (LLM synthesis)
  ├── Valuation (sector PE/PS/EV, reverse DCF, FCF yield)
  ├── Forensic (Beneish, Piotroski, accruals, earnings quality)
  ├── Technical (RSI, SMA, momentum, volume, VaR)
  ├── Sell-side (ratings, upgrades, price targets)
  ├── Sentiment (filing NLP, management tone)
  ├── Capital allocation (buyback, dividend, capex)
  └── Insider + institutional (Form 4, 13F flow)
        │
        ▼
Ideas + Research Cards + Chat (via Research Planner)
```

---

## How to Run

```bash
# Backend (from services/api/)
source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Tests (from services/api/)
./scripts/test_local.sh                         # full suite
./scripts/test_local.sh tests/test_X.py -v      # single file, verbose
PYTHONPATH=. pytest tests/test_X.py -v          # manual pytest invocation

# Migrations (from services/api/)
PYTHONPATH=. python scripts/migrate.py

# Frontend (from apps/web/)
npm run dev
```

---

## Engine Pattern — How to Add a New Engine

Every engine file in `services/api/app/engines/` follows this structure. Read an existing engine
(e.g. `forensic_signals.py`, `consensus_engine.py`) before writing a new one.

```python
# app/engines/my_engine.py
from __future__ import annotations
import logging
import os
from datetime import datetime, timezone
from sqlalchemy import text
from ..db import get_engine
from ..core.config import settings

log = logging.getLogger(__name__)

# Tunables — all from env vars with safe defaults, never crash if unset
MY_FEATURE_ENABLED = os.getenv("MY_FEATURE_ENABLED", "1").lower() in ("1", "true", "yes")
MY_FEATURE_TOP_N = int(os.getenv("MY_FEATURE_TOP_N", "50"))


def run_my_engine(symbols: list[str], region: str = "us") -> dict:
    """
    Batch entry point. Called by scheduler or API trigger.
    Always returns {"ok": bool, ...}. Never raises.
    """
    if not MY_FEATURE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            results = _compute(conn, symbols)
            _persist(conn, results)
            conn.commit()
        return {"ok": True, "count": len(results)}
    except Exception as e:
        log.exception("my_engine failed: %s", e)
        return {"ok": False, "error": str(e)}


def fetch_my_signal(symbol: str) -> dict | None:
    """
    Per-symbol fetch for use inside analyst.py or routes.
    Returns None on failure or missing data. Never raises.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT * FROM my_table
                WHERE symbol = :sym
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": symbol}).fetchone()
        return dict(row._mapping) if row else None
    except Exception as e:
        log.warning("fetch_my_signal(%s) failed: %s", symbol, e)
        return None
```

---

## Migration Format — Exact Template

**Naming**: `v<YYYYMMDD>_<NNNN>_<description>.py`
**Location**: `services/api/app/migrations/versions/`
**After writing**: append to `MIGRATIONS` list in `services/api/app/migrations/runner.py`

Current migration count: 80 (v20260213_0001 through v20260405_0082).
Next migration: **v20260405_0083**. Use today's date for the version prefix.

```python
# app/migrations/versions/v20260228_0025_my_table.py
from __future__ import annotations
from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    bool_type = "INTEGER" if is_sqlite else "BOOLEAN"
    json_type = "TEXT" if is_sqlite else "JSONB"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS my_table (
          id         INTEGER PRIMARY KEY {"AUTOINCREMENT" if is_sqlite else "GENERATED ALWAYS AS IDENTITY"},
          symbol     TEXT NOT NULL,
          region     TEXT NOT NULL DEFAULT 'us',
          run_ts     {ts_type},
          my_value   REAL,
          data_json  {json_type},
          created_at {ts_type} DEFAULT {now_expr}
        )
    """))

    if is_sqlite:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_my_table_sym "
            "ON my_table(symbol, region, run_ts)"
        ))
    else:
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_my_table_sym "
            "ON my_table(symbol, region, run_ts DESC)"
        ))
```

Register in `runner.py` — append to the MIGRATIONS list:
```python
from .versions.v20260228_0025_my_table import upgrade as v0025
MIGRATIONS = [
    ...existing entries...,
    ("v20260228_0025", v0025),
]
```

Use `_safe()` helper (already defined in several migration files) when adding columns to
existing tables:
```python
def _safe(conn, sql: str) -> None:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except Exception:
        pass
```

---

## Test Pattern — How to Write Tests

Tests live in `services/api/tests/`. Use SQLite temp DB + monkeypatch. Run migrations before tests.

```python
# tests/test_my_engine.py
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations
from app.engines.my_engine import run_my_engine, fetch_my_signal


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def test_run_my_engine_empty_symbols(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.my_engine.get_engine", lambda: db_engine)
    result = run_my_engine([])
    assert result["ok"] is True


def test_fetch_my_signal_missing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.my_engine.get_engine", lambda: db_engine)
    result = fetch_my_signal("AAPL")
    assert result is None
```

---

## Symbol Lifecycle (Single Source of Truth)

The symbol lifecycle (`app/engines/symbol_lifecycle.py`) is the unified system for tracking what stage every symbol is in for every user. It replaces three overlapping systems (coverage_universe, symbol_priority Hot/Warm/Cold, coverage_slots).

**Lifecycle stages**:
```
INDEXED  →  TRACKED  →  COVERED  →  DEEP_COVERED
   ↑           ↑            ↑              ↑
screener    watchlist    portfolio       top holdings
universe    / ideas      holding         or pinned
```

**Asset type classification**: `classify_asset_type(symbol)` → us_stock, equity_etf, bond_etf, cash_etf, alternative, intl_stock. Cash ETFs and intl stocks max out at INDEXED.

**Automatic transitions**: `sync_lifecycle_from_portfolio(user_id)` is called after every portfolio change (CSV import, broker sync, position update/delete). It promotes held symbols to COVERED, auto-promotes top-N by weight to DEEP_COVERED (respecting plan limits), and demotes sold symbols.

**Plan limits**:
| Plan | DEEP_COVERED | COVERED | TRACKED |
|---|---|---|---|
| Starter | Top 1 by weight | Top 5 by weight | 10 ideas |
| Pro | All ≥ 2% + 75 pinned | All holdings | 30 + watchlist |

**Old modules redirect**: `coverage_manager.py` and `symbol_priority.py` now delegate to `symbol_lifecycle.py` behind a guard (`_is_lifecycle_active()`) that only activates when the lifecycle table has data.

**Key functions**:
- `get_symbol_stage(user_id, symbol)` → stage string
- `get_symbols_for_stage(stage, user_id=None)` → list of symbols
- `pin_symbol(user_id, symbol)` / `unpin_symbol()`
- `get_tracked_symbols(user_id)` → symbols at TRACKED or above

## Pipeline Orchestration (Demand-Driven)

The pipeline orchestrator (`app/engines/pipeline_orchestrator.py`) uses symbol lifecycle stages for scheduling priority:

**Stage → refresh mapping**:
- **DEEP_COVERED** (daily + deep 3-day): Full analyst + forward model + thesis + debate
- **COVERED** (daily): LLM verdict, consensus, forensic, technical
- **TRACKED** (3-day): Consensus, technical, forensic (no LLM)
- **INDEXED** (weekly): Price + profile only

**Freshness tracking** (`data_freshness` table):
- Each (symbol, source) has a `last_refreshed` timestamp
- Sources: consensus (24h), price (2h), technical (4h), sentiment (7d), ratings (24h)
- `is_fresh()` checks age, `mark_refreshed()` updates timestamp

**On-demand refresh** (`ensure_fresh()`):
- Called by advisor chat and research routes before analysis
- Only fetches stale sources — fresh data is served immediately
- Non-blocking: returns stale data if refresh fails

**Scheduler**: `job_orchestrated_refresh` runs every 15 min, processes DEEP_COVERED→COVERED→TRACKED→INDEXED.

---

## Research Planner (Agentic)

The research planner (`app/engines/research_planner.py`) is a lightweight LLM call (~200 tokens via Haiku) that decides what data to assemble for each user query.

**When**: Called before the main advisor LLM to select relevant signal categories.
**Input**: User question + symbols mentioned + portfolio context.
**Output**: `ResearchPlan` with symbols, signals (max 6), peers, depth, framing.

**Example**: "Should I buy TSLA?" → signals: [consensus, valuation, technical, sell_side], peers: [RIVN, GM], framing: buy_decision.

Cached for 5 min. Falls back to generic plan if LLM fails.

---

## Integration Points in analyst.py

`analyst.py` is 5000+ LOC. Read it before touching. Make surgical additions only.

**Where new signals integrate** — search for these landmarks:
- `# --- evidence assembly` or `prepare_symbol_inputs` → where to call `fetch_my_signal(symbol)`
- `signals_merged` dict → where new signal key-value pairs are added
- `analyze_narrative_and_facts(` → LLM call that receives the assembled context
- End of symbol loop after `analyst_persistence.save(` → where thesis_manager/knowledge_base updates go

**Pattern for adding a new signal**:
```python
# Near top of analyst.py — import
from .my_engine import fetch_my_signal

# In evidence assembly, guarded by feature flag
if ANALYST_MY_FEATURE_ENABLED:
    try:
        my_signal = fetch_my_signal(symbol)
        if my_signal:
            signals_merged["my_signal_key"] = my_signal["value"]
            extra_context["my_signal"] = my_signal
    except Exception as e:
        log.warning("my_signal fetch failed for %s: %s", symbol, e)
```

**Rule**: never remove existing logic. Never break the existing pipeline. All new code paths
are additive and guarded by env vars that default to the safe/disabled state.

---

## Coverage Tier Awareness

Analyst.py routes symbols to different analysis depths based on lifecycle stage:
- `deep_covered` (maps to `active_coverage`) → full deep path: forward model + comps + forensic + consensus + thesis + debate
- `covered` (maps to `watching`) → partial: consensus + forensic + LLM verdict
- `tracked` (maps to `discovery`) → basic: consensus + forensic signals only, no LLM
- `indexed` → price + profile only

Use `symbol_lifecycle.get_symbol_stage(user_id, symbol)` or the backward-compatible wrappers:
`coverage_manager.get_coverage_tier(user_id, symbol)` which maps stages to old tier names.

---

## Scheduler Job Pattern

Add to `services/api/app/workers/scheduler.py`:

```python
def job_my_feature():
    log.info("scheduler: starting my_feature")
    try:
        from app.engines.my_engine import run_my_engine
        from app.engines.coverage_manager import get_all_active_coverage_symbols
        symbols = get_all_active_coverage_symbols(region="us")
        result = run_my_engine(symbols=symbols, region="us")
        log.info("scheduler: my_feature done: %s", result)
    except Exception as e:
        log.exception("scheduler: my_feature failed: %s", e)

# Inside start_scheduler():
sched.add_job(job_my_feature, CronTrigger(hour=2, minute=30),
              id="my_feature", replace_existing=True, max_instances=1, coalesce=True)
```

**Note**: Prefer demand-driven via `pipeline_orchestrator` over new cron jobs.
New data sources should register in `symbol_priority.FRESHNESS_HOURS` and
add a refresher function in `pipeline_orchestrator._REFRESHERS`.

---

## Route Pattern

Add to `services/api/app/routes/engines.py` (append near end of file):

```python
@router.get("/engines/my-feature/{symbol}")
async def get_my_feature(
    symbol: str,
    region: str = "us",
    user=Depends(get_current_user_optional),
):
    from app.engines.my_engine import fetch_my_signal
    result = fetch_my_signal(symbol.upper())
    if result is None:
        raise HTTPException(status_code=404, detail=f"No data for {symbol}")
    return result
```

For portfolio routes, add to `services/api/app/routes/portfolio.py`.

---

## Environment Variables

Add new config fields to `services/api/app/core/config.py` in the `Settings` class:
```python
MY_FEATURE_ENABLED: bool = True
MY_FEATURE_TOP_N: int = 50
```

All new features must have an env var gate defaulting to a safe value.
Features that only run for `active_coverage` symbols can default to `True`
(they're gated by coverage tier before reaching the feature flag check).

---

## Key Tables Available for Engines to Read

| Table | Key Columns | Used For |
|---|---|---|
| `portfolio_positions` | account_id, symbol, user_id, qty, avg_cost, mkt_value | User holdings |
| `user_screener_rankings` | symbol, rank, score_total, sector, market_cap | Screened universe |
| `company_facts` | symbol, concept, unit, value, period_end, fy, fp, form | XBRL fundamentals |
| `company_docs` | symbol, doc_type, content, published_at, metadata_json | SEC filing text |
| `analyst_rankings` | symbol, analyst_view, conviction, upside_pct, target_range, run_ts | Analyst outputs |
| `market_price_daily` | symbol, region, ts, close, volume | OHLCV history (2.3M+ rows) |
| `consensus_estimates` | symbol, period_end, eps_est_mean, rev_est_mean | FMP forward estimates |
| `sell_side_ratings` | symbol, buy_count, hold_count, sell_count, consensus_rating | Analyst ratings |
| `filing_sentiment` | symbol, management_tone, guidance_direction, sentiment_score | Filing NLP |
| `data_freshness` | symbol, source, last_refreshed, next_due | Pipeline orchestrator tracking |
| `symbol_lifecycle` | user_id, symbol, asset_type, stage, portfolio_weight, is_pinned | **Primary** — unified lifecycle stage per user+symbol |
| `coverage_universe` | user_id, symbol, tier, removed_at | Legacy coverage (redirects to symbol_lifecycle) |
| `forensic_signals` | symbol, beneish_m, beneish_flag, piotroski_f, accruals_ratio | Quality flags |
| `insider_signals` | symbol, net_buy_90d_usd, exec_buy_count | Insider activity |
| `forward_models` | symbol, scenario_json, intrinsic_value_json, wacc | Forward projections |
| `thesis_versions` | symbol, user_id, view, conviction, thesis_json | Living thesis |
| `user_daily_usage` | user_id, usage_date, chat_count, research_count | Tier rate limiting |
| `user_subscriptions` | user_id, tier, trial_ends_at, stripe_subscription_id | Billing state |

---

## External Data Sources

| Source | Purpose | Tier | Status |
|---|---|---|---|
| FMP | Forward estimates, price targets, ratings, upgrades | Starter ($22/mo) | **Active** |
| Polygon | Daily OHLCV, options flow | Massive (paid) | **Active** — 2.3M rows |
| Finnhub | Basic financials (fallback), quotes | Free | **Active** |
| SEC EDGAR | 10-K/10-Q/8-K filings, Form 4, XBRL | Free (gov) | **Active** |
| Anthropic Claude | LLM synthesis, debate agent, filing NLP (claude-opus-4-6) | Usage-based | **Active** (primary) |
| OpenAI | LLM fallback (gpt-5.2) | Usage-based | **Active** (fallback) |
| Supabase | Auth/JWT | Free tier | **Active** |
| Neon | PostgreSQL database | Free tier | **Active** |
| Stripe | Billing/subscriptions | Per-transaction | **Active** |
| Plaid | Broker sync | Sandbox | **Gated** — needs production access |

---

## Pricing Tiers

| Feature | Starter (Free) | Pro ($19/mo) |
|---|---|---|
| Portfolio upload (CSV + brokers) | Yes | Yes |
| Holdings, P&L, sectors | Yes | Yes |
| Concentration flags | Yes | Yes |
| Stock research | 1/day (verdict + 3 signals) | Unlimited (full depth) |
| AI chat with Dawo | 3 messages/day | Unlimited |
| Daily stock ideas | Top 3 (+ count of hidden) | All with conviction |
| Portfolio review + actions | Blurred preview + upgrade CTA | Yes |
| Risk analytics (VaR, correlation) | Blurred preview + upgrade CTA | Yes |
| New-money allocator | Blurred preview + upgrade CTA | Yes |
| Management sentiment, sell-side | Blurred preview + upgrade CTA | Yes |
| Deep research tools (forensic, valuation, comps, thesis) | "Available on Pro plan" nudge | Yes |
| Deep coverage (DC) column | Lock icons + upgrade tooltip | Toggle on/off per holding |
| Copilot deep tools (forensic_check, valuation_deep_dive, peer_comparison) | Upgrade prompt in response | Yes |
| Symbol lifecycle | Top 1 DEEP_COVERED, top 5 COVERED | All holdings COVERED, ≥2% DEEP_COVERED |

**Upgrade UX principle**: Never completely hide Pro-only content. Starter users see blurred/locked previews with upgrade CTAs everywhere — UpgradeGate (blur+modal) for larger sections, inline upgrade boxes for smaller ones. This applies to: VizPanel alerts, VizPanel ideas, ResearchScreen slots, PortfolioSummaryCard DC column, StockResearchCard DeepSections (comps, insider, forward model, thesis), HoldingDetail forensic section.

**Quota enforcement**: Starter limits are enforced via `check_limit()` / `increment()` in `usage_tracker.py`. Pro users bypass all limits. Deep research endpoints (`/forensic`, `/insider`, `/comps`, `/forward-model`, `/thesis`, `/knowledge`, `/analyst/deep-dive/*`) use `require_plan("pro")` — Starter gets HTTP 403. The frontend detects 403 and shows "Available on Pro plan" with trial CTA instead of error messages. The `/analyst/latest` and `/analyst/latest-bundle` bulk endpoints strip deep fields for Starter users (verdict + conviction only). Copilot tools (`forensic_check`, `valuation_deep_dive`, `peer_comparison`) return upgrade prompts for Starter users in both keyword-match and LLM tool-use paths.

**On-demand research**: When `/analyst/research` finds no existing data and user has quota available, it triggers `run_analyst()` synchronously to generate the research card.

**Multi-account**: Starter and Pro tiers are forced to a single MAIN account. Multi-account support is gated behind Advisor tier (not yet launched).

**Coverage caps**: Symbol lifecycle stages per user are limited by tier via `symbol_lifecycle.py`. Starter: 1 DEEP_COVERED (top by weight), 5 COVERED (top by weight), 10 TRACKED. Pro: all holdings ≥ 2% DEEP_COVERED + 75 pinned, all holdings COVERED, 30 TRACKED + watchlist.

Usage tracking: `app/engines/usage_tracker.py` with `check_limit()` / `increment()`.
Billing state: `app/engines/billing.py` with `is_plan_at_least()`.

---

## Coding Conventions

- `from __future__ import annotations` at top of every Python file
- All env vars: safe defaults, never crash on missing
- All DB ops: `with eng.connect() as conn:` block + explicit `conn.commit()`
- All engine entry points: return `{"ok": bool, ...}`, never raise to caller
- All per-symbol fetches: return `dict | None`, never raise
- Logging: `log = logging.getLogger(__name__)` — use `log.warning/error`, not `print`
- No hardcoded strings for tunables — use env vars
- SQLite + PostgreSQL compatibility in all migrations (check `conn.engine.dialect.name == "sqlite"`)
- Use `AUTOINCREMENT` for SQLite, `GENERATED ALWAYS AS IDENTITY` for PostgreSQL on PK columns
- JSONB columns in PostgreSQL → TEXT columns in SQLite (use `json_type` variable)
- Brand name is **Dawo** everywhere (company and AI advisor are the same entity)
- Accent color: `#3388CC` (vivid navy)

---

## Files NOT to Modify Without Reading Fully First

| File | Size | Rule |
|---|---|---|
| `app/engines/analyst.py` | ~5000 LOC | Read all 5000 lines before touching. Additive edits only. |
| `app/routes/engines.py` | ~6000 LOC | Append new endpoints only. Never remove existing routes. |
| `app/migrations/runner.py` | ~290 LOC | Only append to MIGRATIONS list. Never reorder. |
| `app/workers/scheduler.py` | ~900 LOC | Only add jobs. Never remove existing scheduled jobs. |
| `app/core/config.py` | — | Only add new Settings fields. Never remove or rename existing. |
| `app/engines/advisor.py` | ~700 LOC | Chat logic. Additive only. |
| `app/engines/symbol_lifecycle.py` | ~850 LOC | Unified lifecycle. Read fully before changing transitions or plan limits. |

---

## Frontend Architecture (Screen-Based)

Three-column layout: CopilotPanel (left, resizable) | Content Zone (center, 1fr) | ActionsPanel (right, collapsible).

**Routing**: Hash-based — `#` = Portfolio, `#strategy` = Analysis, `#research` = Research.

**Entry point**: `page.tsx` → `AuthGate` → `AppLayout` (the production layout component).

**Modals**: SlideOver system for Research, HoldingDetail, BrokerConnect, GoalForm. CsvUploadModal is a top-level modal for CSV import (supports both holdings and transaction history).

### Key Frontend Files

| File | Purpose |
|---|---|
| `apps/web/src/app/page.tsx` | Main page, AuthGate → AppLayout |
| `apps/web/src/app/globals.css` | Design system (dark theme + #3388CC accent) |
| `apps/web/src/lib/client.ts` | All API functions (1,500+ lines) |
| `apps/web/src/lib/types.ts` | TypeScript type definitions |
| `apps/web/src/providers/ChatProvider.tsx` | Chat state, streaming, artifact tracking |
| `apps/web/src/components/layout/AppLayout.tsx` | Production 3-column layout (CopilotPanel + Content + ActionsPanel) |
| `apps/web/src/components/layout/TopNav.tsx` | Top navigation bar with screen tabs + action buttons (Goal, Import, Connect) |
| `apps/web/src/components/copilot/CopilotPanel.tsx` | Left panel — Ask Dawo chat (resizable 280-700px) |
| `apps/web/src/components/actions/ActionsPanel.tsx` | Right panel — recommendations, simulations, screener (collapsible) |
| `apps/web/src/components/screens/PortfolioScreen.tsx` | Portfolio holdings, P&L, sectors, risk |
| `apps/web/src/components/screens/AnalysisTerminal.tsx` | Narrative analyst brief, screener, earnings |
| `apps/web/src/components/screens/ResearchScreen.tsx` | Deep stock research with full signal depth |
| `apps/web/src/app/portfolio/CsvUploadModal.tsx` | CSV import modal (holdings + transaction history tabs) |
| `apps/web/src/components/strategy/GoalFormPanel.tsx` | Investment goal creation/editing (in SlideOver) |
| `apps/web/src/components/landing/LandingPage.tsx` | Marketing landing page |

### Streaming
`streamAdvisorMessage()` in `lib/client.ts` uses SSE. ChatProvider detects keywords in messages and calls `setArtifact()` to open relevant cards in SlideOver.

---

## Deployment

| Component | Platform | URL |
|---|---|---|
| Backend API | Fly.io (2 processes: app + worker) | `https://api-morning-silence-6501.fly.dev/` |
| Frontend | Vercel | `https://web-inky-tau-12.vercel.app/` |
| Database | Neon PostgreSQL | (via NEON_CONN_STR secret) |
| Auth | Supabase | (via SUPABASE_URL secret) |

```bash
# Deploy backend (manual)
cd services/api && fly deploy --remote-only --wait-timeout 600

# Frontend auto-deploys from invest-copilot-v1 main branch via Vercel GitHub integration.
# No manual deploy needed — just merge to main.

# Set secrets
fly secrets set KEY=VALUE
npx vercel env add KEY production
```

---

## What's Done vs To Do

### Done (95% signal coverage)
- Valuation: PE, PS, EV/EBITDA, FCF yield, DCF-lite, reverse DCF, sector medians
- Forensic: Beneish M, Piotroski F, accruals, cash conversion, receivables, inventory, goodwill, dilution
- Capital allocation: Buyback yield, dividend sustainability, capex intensity/trend, TSR
- Technical: RSI-14, SMA 50/200, golden/death cross, momentum (1m/3m/6m/12m), volume, mean reversion, VaR, CVaR, beta, capture ratios
- Sell-side: Analyst ratings, upgrades/downgrades, price targets (via FMP)
- Sentiment: Filing NLP via Claude (management tone, guidance direction, key themes)
- Consensus: Forward EPS/revenue estimates via FMP Starter
- Insider: Form 4 net buys, exec vs director activity
- Institutional: 13F flow, top holders (via SEC EDGAR)
- Portfolio: Risk analytics (VaR, CVaR, diversification, correlation matrix)
- Pipeline: Demand-driven orchestrator with freshness tracking
- Symbol lifecycle: Unified INDEXED→TRACKED→COVERED→DEEP_COVERED replacing 3 overlapping systems
- Symbol enrichment: Centralized per-symbol metadata layer (profile, sector, market cap, asset class)
- Pricing: 2-tier (Starter/Pro) with usage tracking, rate limiting, and upgrade nudges everywhere
- Frontend: Screen-based layout (Portfolio, Analysis, Research), CopilotPanel + ActionsPanel, SlideOver modals, landing page, onboarding
- Upgrade UX: Show-don't-hide pattern — all Pro-only content visible as blurred/locked with upgrade CTAs
- ETF verdicts: LLM verdicts (Haiku) for equity ETFs, rule-based for bond/cash/alt ETFs, unified research cards

### To Do (Launch Readiness)
- **Custom domain**: Buy dawo.ai, point to Vercel + update CORS
- **Plaid production**: Apply for production access (1-2 week approval)
- **PostHog/Sentry**: Keys set, verify events flowing
- **Transactional emails**: Welcome, trial expiry, weekly digest (need Resend integration)
- **Mobile polish**: Touch targets 48px, test 375px layout
- **Demo mode**: Sample portfolio without signup
- **Content/SEO**: Blog, public research pages for top 50 stocks

### Signal Gaps (5% remaining)
- Earnings call transcripts NLP (needs FMP Premium)
- Options flow sentiment scoring (Polygon data exists, scoring engine needed)
- Social sentiment (no source integrated)
- ESG/governance (no source integrated)

---

## Session Workflow

### For backend engine work:
1. Read this CLAUDE.md
2. Read relevant engine files and tests
3. Write migration → register in runner.py → write engine → write tests
4. Integration edits (analyst.py, scheduler.py, routes) — additive only
5. Register in `symbol_priority.FRESHNESS_HOURS` and `pipeline_orchestrator._REFRESHERS`
6. Run: `cd services/api && ./scripts/test_local.sh tests/test_[name].py -v`
7. Fix failures, then full suite: `./scripts/test_local.sh`

### For frontend work:
1. Read this CLAUDE.md
2. Read `lib/client.ts` (API functions), `lib/types.ts` (types)
3. Read existing component being modified
4. Make changes, verify with `npm run dev`
5. Type check: `npx tsc --noEmit`
