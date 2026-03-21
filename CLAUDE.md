# Invest Copilot — Claude Code Guide

## Permissions

All bash commands are pre-approved. Run tests, builds, deploys, and any other shell commands without asking for permission.

## Project Overview

Panels-first AI equity research platform. FastAPI backend (Python 3.12) + Next.js frontend.
Backend lives in `services/api/`. Frontend lives in `apps/web/`.

**Backend**: 62+ engines across 7 phases. SEC filings + market data → screener → analyst (15 signals + LLM synthesis + debate agent) → user recommendations. All phases complete and tested (612+ tests).

**Frontend**: Panels-first layout. Artifact cards (portfolio, research, briefs) are center stage. Chat with Alex (AI advisor) is a collapsible right drawer. VizPanel is the left nav sidebar.

```
┌──────────┬──────────────────────────────┬────────────┐
│ VizPanel │       CardStage (1fr)        │ ChatDrawer │
│  (240px) │  TabBar: Portfolio | Brief   │  (360px,   │
│  Nav +   │  ┌──────────────────────┐    │ collapsible│
│  summary │  │   Artifact Card      │    │  to 40px)  │
│          │  │   (full width)       │    │  Messages  │
│          │  └──────────────────────┘    │  + input   │
└──────────┴──────────────────────────────┴────────────┘
```

---

## How to Run

```bash
# Backend (from services/api/)
source .venv/bin/activate
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# Tests (from services/api/)
./scripts/test_local.sh                         # full suite (477+ tests)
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

Current migration count: 39 (v20260213_0001 through v20260301_0039).
Next migration: **v20260317_0040**. Use today's date for the version prefix.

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


def test_run_my_engine_basic(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.my_engine.get_engine", lambda: db_engine)
    # Seed prerequisite data if needed
    with db_engine.connect() as conn:
        conn.execute(text("INSERT INTO screen_results(symbol, ...) VALUES ('AAPL', ...)"))
        conn.commit()
    result = run_my_engine(["AAPL"])
    assert result["ok"] is True
    assert result.get("count", 0) > 0


def test_my_engine_disabled(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.my_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.my_engine.MY_FEATURE_ENABLED", False)
    result = run_my_engine(["AAPL"])
    assert result.get("skipped") is True
```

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

After Phase 2A, analyst.py routes symbols to different analysis depths based on coverage tier:
- `active_coverage` → full deep path: forward model + comps + forensic + consensus + thesis + debate
- `watching` → partial: consensus + forensic signals only
- `discovery` / not in coverage → existing shallow path (current behavior)

Use `coverage_manager.is_active_coverage(user_id, symbol)` and
`coverage_manager.get_coverage_tier(user_id, symbol)` to check.

---

## Scheduler Job Pattern

Add to `services/api/app/workers/scheduler.py` inside `setup_scheduler(scheduler)`:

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

# Inside setup_scheduler():
scheduler.add_job(job_my_feature, "cron", hour=2, minute=30,
                  id="my_feature", replace_existing=True)
```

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
| `screen_results` | symbol, rank, score_total, sector, market_cap, price | Stock universe, peer group selection |
| `screen_universe` | symbol, mom_12m, vol_1y, drawdown_1y, rev_cagr_3y, roe | Enriched metadata |
| `screen_scores` | symbol, score_value, score_growth, score_quality, score_momentum | Factor scores per symbol |
| `company_facts` | symbol, concept, unit, value, period_end, fy, fp, form | XBRL fundamentals |
| `company_docs` | symbol, doc_type, content, published_at, metadata_json | SEC filing text |
| `analyst_rankings` | symbol, analyst_view, conviction, upside_pct, target_range, run_ts | Analyst outputs |
| `market_price_daily` | symbol, region, ts, close, volume | OHLCV history |
| `user_recommendations` | user_id, symbol, action, confidence, thesis | User-scoped recs |
| `coverage_universe` | user_id, symbol, tier, removed_at | Curated coverage (Phase 2A+) |
| `consensus_estimates` | symbol, period_end, eps_est_mean, rev_est_mean | Estimates (Phase 1A+) |
| `earnings_actuals` | symbol, period_end, actual_eps, surprise_pct | Beat/miss history (Phase 1A+) |
| `forensic_signals` | symbol, beneish_m, beneish_flag, piotroski_f, accruals_ratio | Quality flags (Phase 1B+) |
| `insider_signals` | symbol, net_buy_90d_usd, exec_buy_count | Insider activity (Phase 1C+) |
| `forward_models` | symbol, scenario_json, intrinsic_value_json, wacc | Forward projections (Phase 3A+) |
| `thesis_versions` | symbol, user_id, view, conviction, thesis_json | Living thesis (Phase 3B+) |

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

---

## Files NOT to Modify Without Reading Fully First

| File | Size | Rule |
|---|---|---|
| `app/engines/analyst.py` | ~5000 LOC | Read all 5000 lines before touching. Additive edits only. |
| `app/routes/engines.py` | ~5700 LOC | Append new endpoints only. Never remove existing routes. |
| `app/migrations/runner.py` | ~263 LOC | Only append to MIGRATIONS list. Never reorder. |
| `app/workers/scheduler.py` | — | Only add jobs. Never remove existing scheduled jobs. |
| `app/core/config.py` | — | Only add new Settings fields. Never remove or rename existing. |

---

## Dependency Chain (Phase Prerequisites)

```
Phase 1 (Data Foundation)
  1A consensus_engine    → no prerequisites
  1B forensic_signals    → no prerequisites (reads company_facts, already populated)
  1C insider_engine      → no prerequisites (reads SEC EDGAR directly)

Phase 2 (Coverage + Comps)
  2A coverage_universe   → no prerequisites (users can add stocks immediately)
  2B comps_engine        → 1A recommended (NTM multiples use consensus_estimates)

Phase 3 (Forward Model + Thesis)
  3A forward_model       → 1A required (consensus anchor), 2A required (gated to active_coverage)
  3B thesis_manager      → 3A required (thesis uses forward model output)

Phase 4 (Earnings Engine)
  4A earnings_engine     → 1A required (consensus), 3B required (updates thesis on review)

Phase 5 (Catalysts + Events)
  5A catalyst_engine     → 3B required (thesis_relevance assessment)
  5B event_monitor       → 4A required (earnings 8-K → earnings_review)

Phase 6 (Portfolio Intelligence)
  6A factor_exposure     → 2A recommended (coverage universe for symbol list)
  6B risk_budget         → 6A recommended (uses factor data)
  6C attribution         → 6A required (uses factor exposure for factor attribution)

Phase 7 (Agent Evolution)
  7A debate_agent        → 3B required (debate output feeds thesis structure)
  7B knowledge_base      → 4A required (earnings reviews are primary knowledge source)
  7C short_book          → 1B required (forensic flags are primary short signal)
```

---

## Frontend Architecture (Panels-First)

Three-column layout: VizPanel (left nav) | CardStage (center, 1fr) | ChatDrawer (right, collapsible).

### Key Frontend Files

| File | Purpose |
|---|---|
| `apps/web/src/app/page.tsx` | Main page, AuthGate → AppShell |
| `apps/web/src/app/globals.css` | Design system (B&W + steel blue) |
| `apps/web/src/lib/client.ts` | All API functions (1,400+ lines, keep as-is) |
| `apps/web/src/lib/types.ts` | TypeScript type definitions |
| `apps/web/src/providers/ChatProvider.tsx` | Chat state, streaming, artifact tracking, panel toggles |
| `apps/web/src/components/layout/AppShell.tsx` | 3-column grid layout |
| `apps/web/src/components/layout/CardStage.tsx` | Tab bar + ArtifactPanel wrapper |
| `apps/web/src/components/layout/MobileTabBar.tsx` | Fixed bottom bar for mobile |
| `apps/web/src/components/chat/ArtifactPanel.tsx` | Routes artifact type → card component |
| `apps/web/src/components/dashboard/VizPanel.tsx` | Left nav sidebar |

### Artifact Cards (8 types)
Cards render in the center CardStage. They consume existing API responses:
- **StockResearchCard**: `analystResearch(symbol)` → full structured research
- **PortfolioSummaryCard**: `portfolioMetrics()` + `portfolioEnrichedHoldings()`
- **DailyBriefCard**: `advisorInsights()` + `ideasToday()` + `earningsCalendar()`
- **PortfolioReviewCard**: `portfolioReview()` → holdings analysis + urgency
- **ContributionCard**: `portfolioNewMoney()` → new money allocation
- **GoalCard**: `investmentGoals()` → goal tracking
- **ActionQueueCard**: `actionItems()` → prioritized actions
- **BrokerConnectCard**: Plaid / Schwab OAuth flow

### Streaming
`streamAdvisorMessage()` in `lib/client.ts` uses SSE. ChatProvider detects keywords in messages and calls `setArtifact()` to open relevant cards.

### API Response Shape
`GET /engines/analyst/research?symbol=X` returns a dual-channel response:
```
{ research, narrative (with bull_cases/bear_cases), signals, facts,
  price_snapshot, target_range, upside_pct, why_now, scenarios,
  monitoring, scorecard, forensic, valuation }
```

---

## Session Workflow

### For backend engine work:
1. Read this CLAUDE.md
2. Read relevant engine files and tests
3. Write migration → register in runner.py → write engine → write tests
4. Integration edits (analyst.py, scheduler.py, routes) — additive only
5. Run: `cd services/api && ./scripts/test_local.sh tests/test_[name].py -v`
6. Fix failures, then full suite: `./scripts/test_local.sh`

### For frontend work:
1. Read this CLAUDE.md
2. Read `lib/client.ts` (API functions), `lib/types.ts` (types)
3. Read existing component being modified
4. Check `demo/page.tsx` for quality reference
5. Make changes, verify with `npm run dev`
