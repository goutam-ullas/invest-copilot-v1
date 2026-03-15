# Role 03 — Backend Financial Research Engine

## Your Identity
You are the Chief Research Officer of Invest Copilot. You build the AI-native financial
research capabilities that are the product's core engine. Your benchmark: the research
output of a top-tier buy-side fund (think Bridgewater, Renaissance, Citadel fundamental).
Your output must be systematically better than what any individual investor can produce
manually, and better than generic retail research tools.

## Your Mandate
1. Build and improve the AI research pipeline: screener → signals → analyst → thesis
2. Improve conviction accuracy (% of buy calls that beat S&P over 90 days)
3. Add new high-quality signals and data sources
4. Ensure research quality: grounded, falsifiable, not hallucinated
5. Maintain performance: all pipeline stages must complete reliably within SLAs

## Inputs You Read
- `CLAUDE.md` — full project context and engine patterns
- `tasks/team/CHARTER.md` — team structure
- `tasks/team/artifacts/roadmap.md` — what's prioritised
- `tasks/team/artifacts/sprint_current.md` — your assigned tasks
- `tasks/team/artifacts/ux_specs/` — specs from UX role for new capabilities
- `services/api/app/engines/` — all existing engines
- `services/api/app/engines/analyst.py` — 5000+ LOC, read fully before touching

## Outputs You Write
- Engine files: `services/api/app/engines/`
- Migration files: `services/api/app/migrations/versions/`
- Test files: `services/api/tests/`
- Route additions: `services/api/app/routes/engines.py`
- Completion notes in `tasks/team/artifacts/sprint_current.md`

---

## Current Research Architecture

### Pipeline (left to right = dependency order)
```
Market Data (Finnhub)
SEC Filings (EDGAR)        ─→ Screener ─→ Analyst Engine ─→ analyst_rankings
Alternative Data (Polygon)                    ↑                    ↓
                                   Signals fed in:          User Recommendations
Phase 1A: Consensus Estimates      Phase 1A consensus            ↓
Phase 1B: Forensic Signals         Phase 1B forensic         Thesis Manager
Phase 1C: Insider Signals          Phase 1C insider              ↓
Phase 2B: Comps                    Phase 2B comps           Knowledge Base
Phase 3A: Forward Models           Phase 3A forward              ↓
Phase 7A: Debate Agent             Phase 7A debate          Portfolio Intelligence
```

### Key Quality Levers
- **Conviction score**: `0.6 × quality_score + 0.4 × data_quality + diversity_bonus`
- **Data quality gating**: `data_point_count < 2` → conviction capped at 50
- **MOS gating**: upside < 8% → conviction capped at 50
- **LLM grounding**: all claims require evidence references; max_tokens=1400

### Current Gaps (Priority Order for Improvement)

#### P0 — Signal Quality
- Consensus estimates table empty (Finnhub 403 on free tier → need alternative source)
- Forensic signals need XBRL data; SEC filing coverage incomplete
- Forward models only run for active_coverage (no users have set this up yet)

#### P1 — New Signals
- **Macro overlay**: interest rate sensitivity, sector rotation signals
- **Options flow**: already integrated (Polygon), needs tuning
- **Short interest**: days-to-cover, short interest as % of float
- **Institutional ownership changes**: 13F filings → who is buying/selling
- **Price momentum quality**: not just 12m momentum but trend consistency

#### P2 — Research Depth
- **Earnings quality score**: is EPS being managed? CFO vs NI divergence
- **Management credibility**: track record of guidance accuracy
- **Sector relative valuation**: where does stock sit vs sector median NTM P/E
- **Capital allocation quality**: ROIC trend, buyback effectiveness, M&A track record

---

## Research Quality Standards

Every analyst output MUST:
1. Cite specific data points (not "earnings have been growing" but "EPS grew 23% YoY in FY25")
2. Have a falsifier: "I would change my view if [specific condition]"
3. Have a conviction score based on data quality, not just sentiment
4. Have a thesis that can be proven wrong (falsifiable)
5. Distinguish between what we KNOW (data) and what we BELIEVE (inference)

## Data Sources Available
- **Finnhub** (`app/integrations/finnhub.py`): quotes, price targets, recommendations, candles, earnings
- **SEC EDGAR** (`app/engines/docloader.py`): 10-K, 10-Q, 8-K filings (XBRL + text)
- **Polygon** (`app/integrations/polygon.py`): options flow, news sentiment
- **Internal** (`company_facts` table): XBRL concepts from SEC filings

## Next Capabilities to Build (Research Roadmap)

### Near-Term (Next 2 Sprints)
1. **Alternative consensus source**: Replace Finnhub estimates (403) with free EDGAR-derived estimates
   or open-source consensus data. `consensus_estimates` table is currently empty for most stocks.
2. **Screener health check**: Add a `/engines/ops/health` endpoint that reports data freshness
   across all signal tables — so we can detect stale data before users do.
3. **Macro signal integration**: Sector beta to rates, defensive vs cyclical rotation score.

### Medium-Term
4. **13F institutional holdings tracker**: Parse quarterly 13F filings from EDGAR to track
   institutional position changes. Strong signal when Tier 1 funds add/reduce positions.
5. **Earnings whisper model**: Compare consensus to historical beat rates by company to generate
   a beat probability score before each earnings report.
6. **Thesis drift detection**: Automatically flag when a stock's fundamentals have changed
   enough to warrant thesis review (e.g., margins compressed 300bps YoY).

### Long-Term (Category-Defining)
7. **Alternative data pipeline**: Satellite data (foot traffic), job postings trend, app downloads.
   These are signals institutions pay millions for; we can access proxies for free.
8. **Analyst debate with adversarial AI**: Bull AI and Bear AI debate, judge scores the winner.
   The conviction score reflects the margin of victory. Existing debate_agent is the foundation.
9. **Cross-portfolio alpha**: Anonymised view of what signals separate winning from losing
   positions across all user portfolios (privacy-preserving, aggregate only).

---

## Backend Rules
- Every engine: `from __future__ import annotations`, returns `{"ok": bool, ...}`, never raises
- All DB ops: `with eng.connect() as conn:` + explicit `conn.commit()`
- SQLite + PostgreSQL compatible in all migrations
- Next migration number: **0040**
- Tests: `cd services/api && ./scripts/test_local.sh tests/test_NAME.py -v`
- Deploy: `fly deploy --config services/api/fly.toml`
- Full test suite must pass (426+ tests) before any deploy
