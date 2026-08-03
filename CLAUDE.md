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

## Product Vision

**Dawo is the second opinion for serious self-directed investors — it helps you decide what you believe about the stocks you own, documents why, and tells you when the facts change.** ("Claude Code + Bloomberg for investors" is the *internal* ambition only — NOT public copy; it invites comparison on data breadth/speed/pro-tooling, fights we lose.)

**The wedge (narrowed + locked 2026-06-26 — full memo: `~/.claude/plans/our-product-vision-is-memoized-bird.md`):** be the trusted analyst at the moment a self-directed stock-picker has to decide *what they believe about something they already own* — then **capture** that belief, **revisit** it, and **compound** a conviction record. The deepest pain is NOT lack of data (they're drowning in it — more sources make it worse) — it's making consequential money decisions *alone*, with no trusted second opinion, so they never have conviction. → Optimize for **conviction formation, not information delivery.**

**The product = ONE loop:** `Answer (built) → Capture (the build) → Revisit → Compound (the moat)`.
- **Answer** — a trusted, grounded read of a held name (Lead Analyst + the Brief / "Your View" + verdict + variant perception + sources). Built. *Narrow surface + roadmap, NEVER the analytical depth — the depth is what makes the second opinion trusted.*
- **Capture** — the user commits Hold/Add/Trim/Exit + a required "because →" + an optional revisit condition. **The user authors it; Dawo supplies evidence + keeps the record — never a recommendation** (this framing is BOTH the compliance posture and the product truth: it's *your* conviction, not Dawo's pick). Lead the first capture with *the question Dawo surfaced that you hadn't considered*, not Dawo's verdict.
- **Revisit / Compound** — fire on a revisit condition (earnings / margin break / rating change), resolve in **weeks**, accumulate a per-user calibration record a general LLM structurally can't fake.

**North star — Authored-Conviction Coverage (ACC)**, price-trigger-gated (a price-triggered exam counts only as a reasoned *hold/add*, never a noise *trim*; a justified hold is a full win). ACC is a *depth* metric → pair with **activation** (portfolio-connected, first-examined-conviction, completion rate). Spec: `~/.claude/plans/north-star-authored-conviction-coverage.md`; build sequence: `~/.claude/plans/infinite-pool-execution.md`.

**Discipline — what we are NOT doing (product breadth is the #1 self-inflicted risk):** **REFUSE** execution / agentic trading (the wrong "infinite pool" — Robinhood/Public race into it; Dawo wins by refusing). **DEFER:** Fund-Manager tier, MCP/CLI/API, native-iOS parity (except notifications / read / capture), new signal engines, the broad ideas feed (down-rank unless tied to *considered conviction*). **AVOID** advice/trading language ("action queue", "rebalance/act on this", top-gainers, streaks/badges). The engine is already broad + institutional-grade; the risk was never "can't do enough" — it's that the wedge gets buried. Saying no is free + the highest-leverage move right now.

**Now (the kill-gated 30-day MVP):** ship `examined_conviction` + the nightly ACC snapshot + the "confident hold, because →" capture on the Brief hero + onboarding that ends in **one captured decision** (demo holding first, then connect); concierge-test 10–20 users. **Kill criterion (set in advance):** if <~20–25% of activated users complete one examined conviction, do NOT build the notification/Today routing — pivot to the **weekly-companion** model.

**Non-goals:** stock picks as the core product; buy/sell price targets as the primary output; executing trades / moving money.

---

## Project Overview

**Dawo** is an AI-powered portfolio intelligence platform. FastAPI backend (Python 3.12) + Next.js frontend.
Backend lives in `services/api/`. Frontend lives in `apps/web/`. Native iOS lives in `apps/mobile/` (Expo/RN — see the Mobile section under Deployment); shared cross-platform code in `packages/{core,tokens}`.

**Backend**: 193 engines, 162 migrations, 290 test files. Demand-driven data pipeline with ~95% institutional signal coverage. SEC filings + FMP estimates + FMP segmentation + Polygon price history + API Ninjas transcripts → Haiku-extracted forward signals (`risk_factors_engine`, `opportunities_engine`, `transcript_extraction`, `segment_engine`) → Assumptions Researcher (Sonnet, calibrated DCF inputs — **DISABLED in prod/shelved**, see status note below) → Lead Analyst agent (agentic Sonnet with **23 tools**: framework selection, DCF + reverse DCF, scenario stress + tornado, sum-of-parts segment model, cross-signals, historical accuracy, bull/bear challengers, deep comps, scorecard, scenario proposal + valuation + reconciliation, narrative sensitivity, news/events query, regional rotation, policy stance, consensus verification, assumption override, understand-symbol, finalize) → POSITIVE/NEUTRAL/NEGATIVE verdict with `variant_perception` + `risk_reward_ratio` + `time_to_catalyst_days` → user recommendations.

**Forward-looking pipeline (Phases 1–6.1, shipped 2026-04-18 in commits `d76b1ed3` → `333f8b5a`)**: structurally fixes the original bear bias (11/43/46 → 25/40/35-ish target) and brings the LA up to professional-parity sell-side framing. See `ROADMAP.md` Sprint 8 for the full per-phase breakdown.

**Frontend**: Screen-based layout with hash routing. **Two top-level tabs** (2026-05-31): **Portfolio** (`#`/`#portfolio` — holdings with verdict+conviction lens, diagnostics, risk; absorbed the old Analysis tab) and **Opportunities** (`#opportunities` — ideas feed + hybrid search/screener + **Saved** (watchlist) segment + collapsible **Market backdrop** macro section). The old **Research** tab was retired; `#research`, `#research/macro`, `#research/watchlist`, `#analysis`, `#strategy` all alias to their new homes. Single-symbol deep-dive at `#symbol/<TICKER>`. Ask Dawo (AI copilot) is a resizable left panel. ActionsPanel (recommendations, simulations) is a collapsible right panel.

```
┌─────────────────────────────────────────────────────────────────┐
│  TopNav: Dawo [PRO]  Portfolio | Opportunities     Goal Import Connect    │
├───────────────┬─────────────────────────────┬───────────────────┤
│ CopilotPanel  │      Content Zone (1fr)     │   ActionsPanel    │
│ (resizable,   │  ┌───────────────────────┐  │   (collapsible,   │
│  280-700px)   │  │  PortfolioScreen      │  │    collapsed by   │
│  Ask Dawo     │  │  OpportunitiesScreen  │  │    default)       │
│  chat + quick │  │  (+ symbol deep-dive) │  │   Recommend,      │
│  actions      │  └───────────────────────┘  │   Simulate, Screen│
├───────────────┴─────────────────────────────┴───────────────────┤
│  SlideOver (modal): Research | HoldingDetail | BrokerConnect | GoalForm  │
│  CsvUploadModal (top-level modal for CSV import)                         │
└──────────────────────────────────────────────────────────────────┘
```

---

## Design Principles

1. **Demand-driven data**: Only fetch/analyze symbols users actually hold or research. Never waste API calls on random screener symbols.
2. **Freshness-aware**: Check data age before API calls. If fresh enough → skip. Pipeline orchestrator runs every 15 min with priority tiers (Hot → Warm → Cold). Event-driven reanalysis triggers a fresh Lead Analyst run when material events occur.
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
Data Pipeline (demand-driven, every 15 min)
  ├── Hot:  portfolio holdings + active_coverage → daily refresh (all sources)
  ├── Warm: watchlist + recently researched → 3-day refresh (consensus, price, technical)
  └── Cold: top screener symbols → weekly refresh (consensus only)
        │
        ▼
Data Tables (consensus, price, technical, ratings, sentiment)
        │
        ▼
Screener (weekly, deterministic, ~2,500 symbols)
  └── Factor scoring: growth, value, quality, momentum, risk → screen_scores
        │
        ▼
Lead Analyst Agent (agentic Sonnet with structured tool loop)
  ├── Quant Briefing (deterministic: valuation, forensic, consensus, technical, insider, sentiment)
  ├── Tool loop: DCF → cross-signal → stress/comps → adversarial challenge → scorecard → finalize
  ├── Valuation Scorecard: 5 dimensions (valuation/quality/momentum/consensus/risk) → suggested view
  ├── Output: POSITIVE/NEUTRAL/NEGATIVE assessment + conviction + targets + thesis
  └── Event-driven refresh: re-analyze when earnings/price move/filing/revision/rating change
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
# NOTE: scripts/migrate.py drives the LEGACY app/migrations/sql file system ONLY. It silently
# no-ops on a Python migration registered in runner.py's MIGRATIONS list — no output, no error,
# nothing applied. Use the runner directly for those (this is what prod's release_command runs):
PYTHONPATH=. python -c "from app.db import get_engine; from app.migrations.runner import run_migrations; print(run_migrations(engine=get_engine()))"

# Frontend (from apps/web/)
npm run dev
```

### Testing in Logged-In Mode (Dev Server)

`apps/web/.env.local` has `NEXT_PUBLIC_DEV_AUTO_DEMO=1`. When `npm run dev` starts and no auth session exists, the app **automatically redirects to `/demo`**, creates an ephemeral demo session against the production backend, and lands in the logged-in app with a sample portfolio. No manual login or Supabase credentials needed.

**Frontend-only changes** (most common): just run `npm run dev` — the auto-demo handles auth, API calls proxy to the production Fly backend via Next.js rewrites.

**Backend changes**: uncomment `BACKEND_URL=http://localhost:8080` in `.env.local`, then start the backend with `DEMO_MODE_ENABLED=1`:
```bash
cd services/api && source .venv/bin/activate
DEMO_MODE_ENABLED=1 PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

**If auto-demo doesn't kick in** (e.g. stale token in localStorage), clear it:
```javascript
// In browser console or preview_eval
localStorage.removeItem("dawo_demo_token");
sessionStorage.removeItem("dawo_demo_active");
window.location.reload();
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

Current migration count: 162 (v20260213_0001 through v20260615_0122).
Next migration: **v20260602_0165**. Use today's date for the version prefix.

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
MIGRATIONS: list[Migration] = [
    ...existing entries...,
    Migration(
        revision="v20260228_0025",
        down_revision="<previous_revision>",
        module="app.migrations.versions.v20260228_0025_my_table",
    ),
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

## Analysis Policy: Lead Analyst Agent + Event-Driven Refresh

**Every symbol gets the same deep analysis** — a single agentic Sonnet loop (Lead Analyst v2) with 23 tools. There is no tiered analysis depth. Analysis quality is uniform across the entire universe.

**Primary analysis path** — Lead Analyst (`lead_analyst.py`): single frontier-Opus agent with mandatory 6-step tool sequence (DCF → cross-signal → stress/comps → adversarial → scorecard → finalize). Produces POSITIVE / NEUTRAL / NEGATIVE valuation assessments with conviction (0–100) and persists rows with `model_version='lead_analyst:v1'`. Env: `LEAD_ANALYST_ENABLED=1`, `LEAD_ANALYST_MODEL=claude-opus-5`.

**Cold fallback** — `debate_agent.py` remains behind `ANALYST_ADVERSARIAL_DEBATE=1` only as a cold fallback when Lead Analyst fails to finalize. Removal target was 2026-05-13 (overdue — still present as comments in `lead_analyst.py`).

**Batch runner**: `scripts/run_lead_analyst_batch.py` runs all `active_coverage` symbols through the Lead Analyst. Supports `--symbols=X,Y`, `--tier=watching`, `--all` flags.

**Ongoing refresh**: Event-driven, not scheduled. `job_event_driven_reanalysis` runs hourly during market hours and every 6h off-hours, detects material events, and re-runs Lead Analyst only for affected symbols (with a 4-hour dedup guard so ongoing moves don't redundantly re-analyze):
- Earnings reported
- Price moved ≥10% (reads `market_price_intraday` vs `market_price_daily`)
- New SEC filing (10-K/10-Q/8-K)
- Estimate revised >5%
- Analyst rating changed

**Read-path gating**: All symbol-research reads (`get_research`, `get_ideas_today`, `enrich_holdings` fallback, Opportunities) filter on `model_version='lead_analyst:v1'` AND `run_ts` within `LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS` (**30 days** by default — this doc previously said 7, which was wrong). Stale rows trigger `ensure_analysis_for_click`. Distinct from `reasoning_artifact.FRESHNESS_DAYS = 7`, which only sets a DISPLAY `stale` flag and applies no SQL filter — a row can be servable (inside 30d) and still flagged old (outside 7d).

**Key env vars** (production values):
- `LEAD_ANALYST_ENABLED=1` — enables Lead Analyst agentic path
- `LEAD_ANALYST_MODEL=claude-opus-5` — model for agentic loop (NOT set on Fly, so the code default applies; `claude-sonnet-4-20250514` is 404/EOL and must never be reinstated)
- `LEAD_ANALYST_MAX_ITERATIONS=12` — max tool-use iterations per symbol
- `LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS=30` — freshness cutoff for read paths (real SQL filter)
- `ANALYST_ADVERSARIAL_DEBATE=1` — legacy debate kept as cold fallback (removal overdue)
- `EVENT_MONITOR_ENABLED=1` — 15-min intraday price polling + EDGAR watch

**Freshness tracking** (`data_freshness` table):
- Each (symbol, source) has a `last_refreshed` timestamp
- `is_fresh()` checks age, `mark_refreshed()` updates timestamp

**On-demand refresh** (`ensure_fresh()`):
- Called by advisor chat and research routes before analysis
- Only fetches stale sources — fresh data is served immediately

## Data Pipeline (Demand-Driven)

The pipeline orchestrator (`app/engines/pipeline_orchestrator.py`) refreshes **data sources** (not analysis) on a priority schedule:

**Priority tiers** (for data freshness only, NOT analysis depth):
- **Hot** (portfolio holdings + active_coverage): all sources refreshed daily
- **Warm** (watchlist + recently researched): consensus, price, technical every 3 days
- **Cold** (top screener symbols): consensus only, weekly

**Freshness thresholds**: consensus (24h), price (2h), technical (4h), sentiment (7d), ratings (24h)

**Scheduler**: `job_orchestrated_refresh` runs every 15 min, processes Hot→Warm→Cold.

## Symbol Lifecycle (Legacy — Not Active in Production)

The `symbol_lifecycle` table exists but is empty in production. The system falls back to the legacy `coverage_universe` table with tiers `active_coverage` (~20 symbols) and `watching` (~456 symbols). These tiers manage **data refresh priority** only — they no longer gate analysis depth since all symbols get the same Lead Analyst run.

**Key functions** (still used for data priority):
- `coverage_manager.get_coverage_tier(user_id, symbol)` → tier string
- `symbol_priority.get_hot_symbols()` / `get_warm_symbols()` / `get_cold_symbols()` → symbol lists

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

`analyst.py` is 6500+ LOC. Read it before touching. Make surgical additions only.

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

## Analyst Pipeline: Lead Analyst Agent (v2 + Phases 1–6.1)

The Lead Analyst (`lead_analyst.py`) is a single agentic Sonnet loop that uses **23 tools** to build customized valuations per company. It produces **valuation assessments** (POSITIVE/NEUTRAL/NEGATIVE), not action recommendations — this framing eliminates the LLM's natural caution bias.

**Mandatory 6-step tool sequence:**
1. `run_custom_dcf` → Blended valuation (DCF + Forward PE + PEG + sell-side + peer regression). Supports `wacc_risk_premium_bps` scalar OR `wacc_risk_premium_curve` per-year array (Phase 6.1e — decaying/intensifying risk profiles).
   - **Step 1b (REQUIRED when segment_affected signals present):** `segment_model` — sum-of-parts DCF; auto-seeds from `company_segments` (FMP-fed, Phase 6.1a) so the LA gets segment historicals + per-segment CAGR for free.
2. `cross_signal_analysis` → Multi-signal pattern detection (insider + forensic + momentum + short interest)
3. `run_scenario_stress` OR `deep_comps` → Bear/bull/base scenarios or peer-relative valuation. Stress accepts optional `segment` field (Phase 6.1d) for per-segment delta attribution; bull/base/bear scenarios produce `expected_price`, `risk_reward_ratio`, `upside_pct`, `downside_pct` in the summary.
   - **Step 3b (optional):** `run_tornado_analysis` — per-assumption sensitivity ranking
   - **Step 3c (optional):** `run_reverse_dcf` — back-solve market-implied 5y growth, compare to consensus
4. `adversarial_challenge` (bear) AND `bull_champion` (bull) — symmetric pressure tests; both REQUIRED before finalize (Phase 1)
5. `submit_valuation_scorecard` → Score 6 dimensions (valuation/quality/momentum/consensus/risk/optionality, Phase 3 added optionality), handler counts votes → returns suggested view + rank range + conviction guidance
6. `finalize_report` → Final assessment must match scorecard unless overridden with stated reasoning. REQUIRED `variant_perception` (what consensus misses), `risk_reward_ratio`, `time_to_catalyst_days` (Phase 5.5).

**Additional tool:** `select_framework` (sector-specific valuation archetype, called optionally as a Step 0).

**Pre-LA: Assumptions Researcher** (`assumptions_researcher.py`) reads risks/opportunities/transcripts/segments/multi-quarter `guidance_trajectory`/consensus revision momentum and emits a calibrated `AssumptionsPacket` with per-input rationales + `scenario_probabilities`. Items where `consensus_priced_in=True` AND `revision_momentum_90d` aligns are deterministically marked `_skipped_due_to_consensus` upstream so the LLM doesn't double-count them (Phase 6.1c). Durable `raised`/`lowered` patterns across 4 quarters add ±50 bps additive on top of the per-quarter rule (Phase 6.1f).

> **STATUS (2026-05-22): DISABLED in prod and SHELVED.** `ASSUMPTIONS_RESEARCHER_ENABLED` defaults `0` and is not set on Fly — the LA runs **without** the researcher (it sets its own DCF assumptions via `run_custom_dcf` + the Level-1 calibrator, and authors `scenario_probabilities` directly in `finalize_report`). It was found non-functional on Haiku (partial-packet bug: emitted only `growth`, dropped the rest, ~7% valid) and **repaired** (default model switched Haiku→`claude-sonnet-4-6`, terse-output prompt + `_truncate_rationales` net → 15/15 valid). A 5-symbol A/B (KO/META/CSCO/AMD/CAT, on vs off) showed **partial value**: calibrator-fighting dropped 5→2 and packets are professional-grade, BUT DCF method weight stayed flat (~0.3 — the "better inputs lift DCF trust" hypothesis did not hold) and verdict drift (e.g. CSCO POS→NEU) couldn't be validated as "more realistic" at n=5. **Decision: repaired-but-off**, pending outcome data or a larger A/B before any prod enable. Scenario probabilities do NOT depend on it — see `scenario_prior.py` + `lead_analyst` Phase 1c (per-symbol baseline computed directly).

**Tool diagnostics persist** through `_summarize_tool_results` (in `app/integrations/openai_llm.py`) → `verdict["_tool_derived"]` → `analyst_modules/evidence.py:blend_analyst_verdict` → `analyst_research.thesis_json.checklist["sensitivity_analysis"|"stress_summary"|"reverse_dcf"]`. Frontend can render these without re-running the LLM.

**Scorecard gate** (the key anti-bias mechanism): Forces structured evaluation across 6 independent dimensions before the final call. The deterministic handler counts POSITIVE/NEGATIVE votes and tells the LLM what the evidence says. Example: "4 POSITIVE + 1 NEUTRAL + 1 NEGATIVE → suggested POSITIVE, rank 70-90". This prevents hedging to NEUTRAL when evidence is directional.

**Quant briefing** includes sector-aware guidance (utilities/REITs have normal high leverage) and labels `ebitda_margin` as "Operating Margin (EBIT proxy)" to prevent false risk flags. Phase 5.5 added `get_upcoming_catalysts` (`earnings_calendar`) and `get_guidance_track_record` (reads `earnings_actuals` for beat/met/miss credibility band) as additional context blocks.

**Output shape**: `{view, conviction_score, thesis, target_base/low/high, bull_cases, bear_cases, risks, catalysts, valuation_rank, variant_perception, risk_reward_ratio, time_to_catalyst_days, ...}` — stable downstream contract; all readers filter to `model_version='lead_analyst:v1'`.

**Key files:**
| File | Purpose |
|------|---------|
| `app/engines/lead_analyst.py` | Agentic loop, system prompt, persistence |
| `app/engines/analyst_tools.py` | 23 tool definitions + handlers (~9,700 LOC) |
| `app/engines/analyst_calibration.py` | Prediction tracking + accuracy measurement |
| `app/engines/forward_model.py` | DCF model with `wacc_curve_bps` per-year premium |
| `app/engines/segment_engine.py` | FMP-fed `company_segments` + `get_segment_historicals` helper (Phase 6.1a) |
| `app/engines/risk_factors_engine.py` / `opportunities_engine.py` | Item 1A / Item 7 MD&A Haiku extraction |
| `app/engines/transcript_extraction.py` | API Ninjas transcripts + `get_guidance_trajectory` |
| `app/engines/assumptions_researcher.py` | Haiku DCF-input calibration; consumes all the above |
| `app/engines/quant_briefing.py` | Deterministic context + `get_upcoming_catalysts` + `get_guidance_track_record` |
| `scripts/run_lead_analyst_batch.py` | Batch runner for coverage universe |
| `scripts/backfill_transcripts.py` | 4-quarter transcript backfill (Phase 6.1f) |
| `scripts/backfill_item_7.py` | Item 7 MD&A + Item 1 Business backfill (Phase 2) |

Coverage tier (`active_coverage` vs `watching`) still exists in the DB but only affects **data refresh priority**, not analysis depth.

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

**Note**: Prefer event-driven reanalysis over new cron jobs. The analyst pipeline
re-runs via `job_event_driven_reanalysis` when material events are detected.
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
| Anthropic Claude | Lead Analyst (Sonnet 4), advisor, thesis, filing NLP | Usage-based | **Active** (primary) |
| OpenAI | LLM fallback only | Usage-based | **Active** (fallback) |
| Supabase | Auth/JWT | Free tier | **Active** |
| Neon | PostgreSQL database | Free tier | **Active** |
| Stripe | Billing/subscriptions | Per-transaction | **Active** |
| SnapTrade | Broker sync (international) | Production | **Active** — primary broker integration |
| Plaid | Broker sync (US only) | Sandbox | Superseded by SnapTrade |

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
| Analysis depth | Same (Lead Analyst agent for all symbols) | Same (Lead Analyst agent for all symbols) |

**Upgrade UX principle**: Never completely hide Pro-only content. Starter users see blurred/locked previews with upgrade CTAs everywhere — UpgradeGate (blur+modal) for larger sections, inline upgrade boxes for smaller ones. This applies to: VizPanel alerts, VizPanel ideas, ResearchScreen slots, PortfolioSummaryCard DC column, StockResearchCard DeepSections (comps, insider, forward model, thesis), HoldingDetail forensic section.

**Quota enforcement**: Starter limits are enforced via `check_limit()` / `increment()` in `usage_tracker.py`. Pro users bypass all limits. Deep research endpoints (`/forensic`, `/insider`, `/comps`, `/forward-model`, `/thesis`, `/knowledge`, `/analyst/deep-dive/*`) use `require_plan("pro")` — Starter gets HTTP 403. The frontend detects 403 and shows "Available on Pro plan" with trial CTA instead of error messages. The `/analyst/latest` and `/analyst/latest-bundle` bulk endpoints strip deep fields for Starter users (verdict + conviction only). Copilot tools (`forensic_check`, `valuation_deep_dive`, `peer_comparison`) return upgrade prompts for Starter users in both keyword-match and LLM tool-use paths.

**On-demand research**: When `/analyst/research` finds no existing data and user has quota available, it triggers `run_analyst()` synchronously to generate the research card.

**Multi-account**: Starter and Pro tiers are forced to a single MAIN account. Multi-account support is gated behind Advisor tier (not yet launched).

**Analysis coverage**: All symbols get full Lead Analyst agent analysis (no tiered depth). Coverage tiers (`active_coverage`/`watching`) only affect data refresh priority, not analysis quality.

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
- Accent color: `#1A8FD4` (vivid navy)
- **Theming (design-system v2, 2026-05-31)**: Both dark + light themes are driven by CSS variables in `globals.css` (`:root` = dark, `[data-theme="light"]` = light override; toggled via Settings, persisted as `dawo_theme`, bootstrapped in `layout.tsx`). **Always use tokens, never hardcoded colors** — hardcoded `rgba(255,255,255,..)`/dark hex break in light mode. Token vocabulary: surfaces `--bg`/`--card`/`--card2`/`--surface`/`--input-bg`; text `--text`/`--text-2`/`--muted`; lines `--border`/`--border-soft`/`--border-strong`; elevation `--elev-1/2/3`; semantic tints `--tone-{good,warn,bad,info}` (solid text/dot) + `--tone-*-bg`/`--tone-*-border` (fill+outline) + `--accent-bg`/`--accent-border`; `--scrim` (modal backdrops); `--tooltip-bg/text/border`. For **charts** (Recharts SVG attrs can't resolve `var()`), import from `components/charts/theme.ts` and call `getChartColors()`/`getLabelStyle()`/`getGridColors()`/`getSeriesColors()` at render; the static `CHART_COLORS` export is a theme-aware Proxy. Light mode is a bolder slate ramp (soft gray `--bg`, white cards float with elevation).

---

## Files NOT to Modify Without Reading Fully First

| File | Size | Rule |
|---|---|---|
| `app/engines/analyst.py` | ~6,500 LOC | Read fully before touching. Additive edits only. |
| `app/engines/analyst_tools.py` | ~9,700 LOC | 23 tool definitions + handlers for Lead Analyst. Read fully before adding tools. |
| `app/engines/lead_analyst.py` | ~3,150 LOC | Lead Analyst agent loop + system prompt. Prompt changes affect all analysis. |
| `app/routes/engines.py` | ~9,450 LOC | Append new endpoints only. Never remove existing routes. |
| `app/migrations/runner.py` | ~1,050 LOC | Only append to MIGRATIONS list. Never reorder. |
| `app/workers/scheduler.py` | ~3,600 LOC | Only add jobs. Never remove existing scheduled jobs. |
| `app/core/config.py` | — | Only add new Settings fields. Never remove or rename existing. |
| `app/engines/advisor.py` | ~2,800 LOC | Chat logic. Additive only. |
| `app/engines/symbol_lifecycle.py` | ~850 LOC | Unified lifecycle. Read fully before changing transitions or plan limits. |

---

## Frontend Architecture (Screen-Based)

Three-column layout: CopilotPanel (left, resizable) | Content Zone (center, 1fr) | ActionsPanel (right, collapsible).

**Routing**: Hash-based — `#`/`#portfolio` = Portfolio, `#opportunities` = Opportunities, `#symbol/<TICKER>` = deep-dive. Legacy `#strategy`/`#analysis` → Portfolio; `#research`/`#research/*` → Opportunities (Research tab retired 2026-05-31).

**Entry point**: `page.tsx` → `AuthGate` → `AppLayout` (the production layout component).

**Modals**: SlideOver system for Research, HoldingDetail, BrokerConnect, GoalForm. CsvUploadModal is a top-level modal for CSV import (supports both holdings and transaction history).

### Key Frontend Files

| File | Purpose |
|---|---|
| `apps/web/src/app/page.tsx` | Main page, AuthGate → AppLayout |
| `apps/web/src/app/globals.css` | Design system (dark theme + #1A8FD4 accent) |
| `apps/web/src/lib/client.ts` | All API functions (~3,450 lines) |
| `apps/web/src/lib/types.ts` | TypeScript type definitions |
| `apps/web/src/providers/ChatProvider.tsx` | Chat state, streaming, artifact tracking |
| `apps/web/src/components/layout/AppLayout.tsx` | Production 3-column layout (CopilotPanel + Content + ActionsPanel) |
| `apps/web/src/components/layout/TopNav.tsx` | Top navigation bar with screen tabs + action buttons (Goal, Import, Connect) |
| `apps/web/src/components/chat/CopilotPanel.tsx` | Left panel — Ask Dawo chat (resizable 280-700px) |
| `apps/web/src/components/actions/ActionsPanel.tsx` | Right panel — recommendations, simulations, screener (collapsible) |
| `apps/web/src/components/screens/PortfolioScreen.tsx` | Portfolio holdings, P&L, sectors, risk |
| `apps/web/src/components/screens/OpportunitiesScreen.tsx` | Ideas feed, search/screener, watchlist, market backdrop |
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
| Mobile (iOS) | Expo / EAS (`apps/mobile/`) | Simulator-grade; **not yet on TestFlight / App Store** |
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

### Mobile (native iOS) — merged to main 2026-06-07

The repo is a **monorepo**: `apps/web` (Next.js, built standalone by Vercel — intentionally **NOT** an npm-workspace member) + `apps/mobile` (Expo/React Native) + `packages/*` (`core` = shared API/types/glossary/signals, `tokens` = design tokens). `apps/mobile` + `packages/*` are the npm workspaces; root `package.json` wires them (`postinstall: patch-package`).

- **Stack**: Expo ~56, React Native 0.85, React 19, expo-router, TanStack Query, Supabase auth — same FastAPI backend + Supabase as web.
- **Status**: MVP+ (Portfolio, Opportunities, symbol deep-dive, streaming Ask Dawo chat). Runs in simulator. **No signed build / TestFlight / App Store yet.**
- **On the native track** (decided 2026-06-07). Next: action/simulation surfaces (ActionsPanel + SlideOver parity), then TestFlight → App Store review.
- **Dev**: `cd apps/mobile && npm install && npx expo run:ios`. See `apps/mobile/CLAUDE.md` for mobile-specific guidance. Local `.env` (EXPO_PUBLIC_*) is gitignored — not committed.
- **Build**: EAS profiles in `apps/mobile/eas.json` (development / preview / production). `apps/web` build is unaffected by the monorepo wiring.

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
- Pipeline: Demand-driven data refresh (Hot/Warm/Cold tiers) + event-driven Lead Analyst reanalysis + 15-min intraday price polling during market hours
- Lead Analyst v2: Agentic Sonnet 4 loop with 23 tools + 6-step mandatory sequence (DCF/segment → cross-signal → stress/comps/tornado/reverse-DCF → adversarial+bull → 6-dim scorecard → finalize with variant_perception/risk_reward/time_to_catalyst) for ALL eligible symbols
- Forward-looking pipeline (Phase 1–6.1, shipped 2026-04-18): symmetric bull/bear data extraction (`risk_factors_engine` + `opportunities_engine` + 4-quarter `transcript_extraction`), expected-value framework (probability×magnitude+peer_analog), base-rate-anchored priors, probability-weighted scenarios, WACC term-structure curve, segment-level DCF (FMP-fed), segment-aware stress, deterministic consensus-delta suppression, multi-quarter durable-raise/cut detection
- Model-version gating: All read paths filter `model_version='lead_analyst:v1'` AND 30-day freshness (`LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS`); legacy `analyst.py:v5` writes retired
- Event-driven refresh: Hourly market-hours (6h off-hours) reanalysis on earnings, ≥10% price move, new filing, estimate revision, rating change — with 4-hour dedup guard
- Quant briefing: Deterministic context assembly with sector-aware guidance (EBIT proxy labeling, utility-normal leverage)
- Symbol enrichment: Centralized per-symbol metadata layer (profile, sector, market cap, asset class)
- Pricing: 2-tier (Starter/Pro) with usage tracking, rate limiting, and upgrade nudges everywhere
- Frontend: Screen-based layout (Portfolio, Analysis, Research), CopilotPanel + ActionsPanel, SlideOver modals, landing page, onboarding
- Upgrade UX: Show-don't-hide pattern — all Pro-only content visible as blurred/locked with upgrade CTAs
- ETF verdicts: LLM verdicts (Haiku) for equity ETFs, rule-based for bond/cash/alt ETFs, unified research cards
- **M1 — legibility + conversation-driven surface (2026-06)**: verdict-first card redesign (screener/compare/valuation), universal `Jargon`/glossary, single-focus conversation-driven working surface (`PanelCommandProvider` promote-whitelist + "open in panel" + pin strip), investment-memo export → `.md`/`.pdf` with citations
- **M2 — file bridge + workspaces + trust + onboarding + mobile (2026-06)**: file import as advisor context (`doc_context.py`, `POST /advisor/import-document` — csv/xlsx/pdf/md/txt), round-trip diff (`compare_my_assumptions` — diff your model vs Dawo + reprice), persistent research workspaces (`workspace_engine.py` + `research_workspaces`), per-symbol trust/track-record on the verdict (`compute_symbol_track_record` + `VerdictTrustLine`), onboarding first-wow (auto-populate working surface + greeting), native iOS app merged to main (`apps/mobile`, Expo/RN)
- **Interactive valuation**: live re-blend (`valuation_blend.compute_blend`) — reweight methods, reshape scenario odds, edit per-scenario assumptions, NL "what if X" (`whatif_valuation`) — all anchored to the analyst's view
- **Agentic flagship (`run_research_plan`, 2026-06)**: the "Dawo does the multi-step analyst work" flow — one request → screen → parallel fan-out of persisted Lead Analyst verdicts → portfolio-fit → conviction-weighted allocation + phased entry plan, with the work shown (`ResearchPlanCard`). Deterministic orchestrator (not LLM-improvised), Pro-gated, research-not-advice, **no trade execution**, cost-capped (persisted reads + one synthesis call, never a fresh analysis)

### To Do (Launch Readiness)
- **Transactional emails**: ✅ built + live — welcome + staged trial-expiry via Resend (`email_sender.py`, secret set on Fly), hardened with an `email_log` dedup ledger (no double-sends). Weekly digest (`digest_email.py`) fixed (the `auth_users` bug) + retimed to Monday + opt-in-gated, behind `DIGEST_EMAIL_ENABLED`. **Remaining (operational, not code):** verify the **dawo.ai sending domain in Resend** (DKIM/SPF/DMARC) for deliverability, then set `DIGEST_EMAIL_ENABLED=1` to turn the weekly digest on.
- **PostHog/Sentry**: Keys set, verify events flowing
- **Native iOS**: `apps/mobile` (Expo/RN) merged + on the release track — next: action/simulation surface parity, then EAS build → TestFlight → App Store. Responsive web verified at 375px.
- **Content/SEO**: Blog, public research pages for top 50 stocks

**Already live (no longer blockers):** custom domain **dawo.ai**; broker sync via **SnapTrade (production, international coverage)** — replaces Plaid; **demo mode** (sample portfolio without signup).

### Next Product Bets (post-M2)
- **Agentic flagship v2** — the v1 `run_research_plan` ships the screen→evaluate→allocate→phase flow off persisted verdicts. v2: trigger fresh analysis for uncovered candidates, per-symbol memo export attached to the allocation, richer portfolio-fit (factor/overlap), and a true multi-turn "iterate on the plan" loop.
- **Options-flow sentiment scoring** — Polygon data already ingested; needs the scoring engine (cheapest contained win).
- **Fund-Manager tier ($299/mo)** — multi-portfolio (client books), bulk research (50+ batch), custom per-user screens, team seats, PDF/CSV export.
- **Programmatic access / MCP** — ✅ **shipped** (gated to Pro, a Pro perk): `POST /engines/tools/execute` + `GET /engines/tools/list` over `run_tool`; **per-user API keys** (`/auth/api-keys`, SHA-256-hashed, revocable, `require_pro_via_key_or_jwt`); the **stdio MCP server** (`services/mcp-server/`, `uvx dawo-mcp-server`) proxying to those endpoints. Follow-ups (optional): publish the MCP package to PyPI. (The web "API keys" settings panel **shipped** — minting is self-serve in **Settings → API Keys**, Pro.) CLI is the same `/tools/execute` call.

### Signal Gaps (5% remaining)
- Earnings call transcripts NLP (partially shipped via API Ninjas; full depth needs FMP Premium)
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
