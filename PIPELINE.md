# Stock Research Pipeline

How a single symbol flows from external data providers through the engine layer into the verdict card the user sees.

This doc is organized along four axes — **Data Sources → Methodologies (Engines) → Assumptions → Process/Flow** — with a final **Gaps & Cleanup** appendix so the live path reads cleanly while known debt stays visible.

Companion docs: [`ARCHITECTURE.md`](./ARCHITECTURE.md) (system-level layout), [`CAPABILITIES.md`](./CAPABILITIES.md) (engine inventory), [`OPS_GUIDE.md`](./OPS_GUIDE.md) (runtime ops).

---

## 1. Data Sources

External providers that feed the pipeline, what each one owns, and where it lands.

### Providers

| Provider | Domain | Entry point |
|---|---|---|
| **Finnhub** | Price snapshots, earnings calendar, analyst ratings, filings metadata | `services/api/app/providers/finnhub.py` |
| **Polygon** | Intraday + historical OHLCV, ticker details | `services/api/app/providers/polygon.py` |
| **FMP (Financial Modeling Prep)** | Fundamentals, ratios, estimates, insider trades | `services/api/app/providers/fmp.py` |
| **SEC EDGAR** | 10-K/10-Q/8-K filings, full text for forensic + sentiment | `services/api/app/providers/edgar.py` |
| **MarketAux** | News headlines + entity-tagged articles | `services/api/app/providers/marketaux.py` |
| **Alpha Vantage** | Fallback fundamentals, FX, commodity prices | `services/api/app/providers/alpha_vantage.py` |
| **Stooq** | Free EOD price history (backup / sparse coverage) | `services/api/app/providers/stooq.py` |
| **Anthropic / OpenAI** | LLM inference for Lead Analyst, debate agent, narrative, ETF verdicts | `services/api/app/llm/` |

### Storage landing zones (Neon Postgres)

All pipeline state lives in Neon Postgres. Supabase is used only for auth — no pipeline tables live there.

| Table | Holds | Written by |
|---|---|---|
| `market_price_daily` | EOD OHLCV | price loader jobs |
| `shared_symbol_packets` | Bundled per-symbol fundamentals + metadata cache | `symbol_packet_builder` |
| `consensus_estimates` | Rolling street estimates (EPS, revenue) | `consensus_refresh` job |
| `earnings_actuals` | Posted earnings (EPS actual/surprise) | `earnings_loader` |
| `estimate_revisions` | Up/down revisions, 30-day deltas | `consensus_refresh` |
| `external_source_snapshots` | Raw provider payloads (idempotent cache) | every provider call |
| `etf_reference` + `etf_constituents` | ETF metadata + holdings | `etf_loader` |
| `coverage_universe` | Active tickers (effective coverage list) | screener job |
| `data_freshness` | Per-domain last-refresh watermarks | orchestrator |
| `analyst_research` | Final verdict card (view, conviction, scorecard, thesis) | Lead Analyst / debate |
| `symbol_assumptions` | Per-symbol calibrated DCF inputs (growth, margins, exit multiple, WACC, confidence, provenance, Haiku research-packet cache) | `assumption_calibrator` (Level 1), `assumptions_researcher` (Level 3) |
| `symbol_assumptions_history` | Append-only snapshot of every calibration run — feeds the Level-4 feedback regression | `assumption_calibrator` |
| `assumption_bias_corrections` | `(sector, dimension)` bias — subtracted from calibrator output when `CALIBRATION_FEEDBACK_ENABLED` | `assumption_calibration_feedback` (Level 4) |

### Refresh cadence (scheduler)

Defined in `services/api/app/scheduler.py`:

- **Sat 02:00** — `screener` (refresh coverage universe)
- **Sun 02:00** — `doc_loader` (new filings, 10-K/10-Q text)
- **Every 6h** — `event_driven_reanalysis` (re-run Lead Analyst when material events detected)
- **Every 15 min** — `event_monitor` (watch for earnings, big price moves, rating changes, new filings)
- **Intraday** — `consensus_refresh`, `forensic_signals`, `price_snapshot`
- **Weekly** — `analyst` full sweep for any tickers missed by event-driven re-runs
- **Weekly** — `etf_verdicts` (rule-based for bond/cash/alt; LLM for equity ETFs)

---

## 2. Methodologies (Engines)

### 2.1 Engines vs. Tools — the distinction

"Engines" and "tools" are often used interchangeably but they're different things in this codebase. The difference matters because the counts look mismatched at first glance (113 engines vs. 13 tools the Lead Analyst can call).

**Engine = a Python module that does computation.**

- Lives in `services/api/app/engines/` (113 `.py` files)
- Plain Python. No LLM required to invoke it.
- Called by: scheduler jobs, FastAPI routes, other engines, **and** tools
- Runs whether or not anyone is doing LLM analysis. Examples:
  - `forensic_signals.py` runs on a schedule to refresh accounting red flags
  - `consensus_engine.py` refreshes street estimates intraday
  - `forward_model.py` computes DCF on demand for any symbol
  - `screener` uses engines to rank the coverage universe weekly

**Tool = a thin adapter that exposes engines to the LLM.**

- All 11 live in `analyst_tools.py`, registered via `_register(name, description, input_schema, handler)` — the 11th, `propose_assumption_override`, is flag-gated by `ASSUMPTION_OVERRIDE_TOOL_ENABLED` and only surfaces to the LLM when on
- Each tool has: a name, a natural-language description (for the LLM to read), a JSON input schema (so the LLM emits valid args), and a handler
- Handlers typically **wrap one or more engines** and return LLM-friendly JSON
- The LLM can only call tools. It cannot reach into engines directly.

**Concrete example.** The tool `run_custom_dcf` (`analyst_tools.py:383`) has this docstring:

> "Run DCF with custom assumptions. Wraps forward_model._project_scenario."

Its handler imports from several engines:

```python
from .forward_model import _extract_historical, _compute_wacc, _project_scenario
from .consensus_engine import fetch_consensus_signals
```

One tool call → the LLM sees one coherent result → several engine functions ran under the hood.

**Why the count mismatch is healthy.** Most engines are not relevant to a live single-symbol analyst conversation. They:

- Run **offline** — schedulers, batch refreshes (`docloader`, `screener`, `coverage_manager`)
- Serve **different surfaces** — portfolio analytics, advisor insights, ETF rollups, billing, evals
- Are **used by tools internally** but not themselves exposed — `forward_model`, `consensus_engine`, `comps_engine`
- Are **infrastructure** — `email_sender`, `demo_seeder`, `eval_*`

Exposing all 113 as tools would overwhelm the LLM's context, let it call things it has no business calling (e.g. `billing.py`), and turn every analyst run into a navigation puzzle. The curated 13 are the **analyst decision funnel**.

**Mental model:**

```
                           ┌──────────────────────────────┐
                           │   Lead Analyst (LLM agent)   │
                           └──────────────┬───────────────┘
                                          │ can only call these
                          ┌───────────────▼────────────────┐
                          │   13 Tools (analyst_tools.py)  │  ← LLM-shaped API
                          │   thin wrappers, JSON schemas  │
                          └───────────────┬────────────────┘
                                          │ each wraps 1..N engines
           ┌──────────────────────────────┼────────────────────────────────┐
           │                              │                                │
     ┌─────▼────────┐            ┌────────▼────────┐             ┌─────────▼────┐
     │forward_model │            │ consensus_engine│             │segment_engine│
     └──────────────┘            └─────────────────┘             └──────────────┘
           ▲                              ▲                                ▲
           │         ┌────────────────────┴────────────────────────────────┘
           │         │ these same engines also called by schedulers, routes, other engines
     ┌─────┴─────────┴────────────────┐
     │  Scheduler jobs, API routes,   │ ← non-LLM callers use engines directly
     │  UI data-fetch handlers        │
     └────────────────────────────────┘
```

### 2.2 Lead Analyst v2 (primary path)

`services/api/app/engines/lead_analyst.py` — single agentic Sonnet loop, replaces the 3-agent debate.

- Model: `claude-sonnet-4-20250514` (env: `LEAD_ANALYST_MODEL`)
- Max iterations: 12 (env: `LEAD_ANALYST_MAX_ITERATIONS`)
- Gate flag: `LEAD_ANALYST_ENABLED=1`
- Output labels: **POSITIVE / NEUTRAL / NEGATIVE** (not BUY/HOLD/SELL)

**Mandatory 6-step tool sequence** — enforced by the scorecard gate:

1. `run_custom_dcf` — forward model, scenario analysis (wraps `forward_model`). Supports both scalar `wacc_risk_premium_bps` and per-year `wacc_risk_premium_curve` (Phase 6.1e).
   - **Step 1b (REQUIRED when segment_affected signals present):** `segment_model` — sum-of-parts DCF; auto-seeds from FMP-fed `company_segments` (Phase 6.1a)
2. `cross_signal_analysis` — reconcile DCF vs comps vs consensus
3. `run_scenario_stress` (accepts optional `segment` field for per-segment attribution; bull/base/bear scenarios produce risk_reward_ratio + expected_price) OR `deep_comps`
   - **Step 3b (optional):** `run_tornado_analysis` — per-assumption sensitivity ranking
   - **Step 3c (optional):** `run_reverse_dcf` — back-solve market-implied growth, compare to consensus
4. `adversarial_challenge` (bear) AND `bull_champion` (bull) — symmetric pressure tests; both REQUIRED before finalize
5. `submit_valuation_scorecard` — score 6 dimensions (valuation, quality, momentum, consensus, risk, optionality), count votes → suggested view
6. `finalize_report` — persist view + conviction + thesis + REQUIRED `variant_perception` + `risk_reward_ratio` + `time_to_catalyst_days`

**13 tools total** (all registered in `services/api/app/engines/analyst_tools.py` via `_register(...)`):

`select_framework`, `run_custom_dcf`, `run_reverse_dcf`, `run_scenario_stress`, `run_tornado_analysis`, `segment_model`, `cross_signal_analysis`, `historical_accuracy`, `adversarial_challenge`, `bull_champion`, `deep_comps`, `submit_valuation_scorecard`, `finalize_report`.

(`propose_assumption_override` is also defined but gated by `ASSUMPTION_OVERRIDE_TOOL_ENABLED` — the tool-filter in `get_analyst_tool_definitions()` hides it from the LLM when the flag is off. When on, the agent can push per-run values for `growth_base`, `growth_bull`, `exit_multiple`, `wacc_risk_free`, `terminal_growth`, or `margin_y5` into a run-scoped `run_overrides` dict that `run_custom_dcf` reads at the top of its precedence ladder — see §3.2.)

**Pre-LA context** is assembled by the **Assumptions Researcher** (Haiku, `assumptions_researcher.py`) which reads filing risks/opportunities, transcript signals (single-quarter + 4-quarter `guidance_trajectory`), consensus revision momentum, and segment historicals; emits a calibrated `AssumptionsPacket` with per-input rationales + `scenario_probabilities`. Items with `consensus_priced_in=True` AND aligned revision momentum are deterministically marked `_skipped_due_to_consensus` upstream so the LLM doesn't double-count them.

**Tool diagnostics persist** through `_summarize_tool_results` in `app/integrations/openai_llm.py` → `verdict["_tool_derived"]` → `analyst_modules/evidence.py:blend_analyst_verdict` → `analyst_research.thesis_json.checklist["sensitivity_analysis"|"stress_summary"|"reverse_dcf"]`. Frontend can render these without re-running the LLM.

### 2.3 Scorecard gate

`analyst_tools.py:1798-1917` (`_handle_submit_valuation_scorecard`) — the decision funnel.

5 dimensions scored 0–100 each, then vote-counted to break the HOLD bias:

1. **Valuation** (DCF + comps)
2. **Quality** (margins, ROIC, balance sheet)
3. **Momentum** (price + earnings revisions)
4. **Consensus** (analyst base PT vs current)
5. **Risk** (stress, forensic, governance)

Vote rule: ≥3 dimensions in one direction → suggested view = that direction. Ties default to NEUTRAL but the agent can override with stated reasoning.

Validated distribution: **25% POSITIVE / 40% NEUTRAL / 35% NEGATIVE** (was 0% / 80% / 20% under debate).

### 2.4 Engine families

113 `.py` files under `services/api/app/engines/`, grouped by role:

| Family | Examples | Purpose |
|---|---|---|
| **Valuation** | `forward_model.py` (DCF), `comps.py`, `target_range.py` | Intrinsic & relative value |
| **Quality** | `quality_score.py`, `balance_sheet.py`, `margin_trend.py` | Moat, durability |
| **Forensic** | `forensic_signals.py`, `accruals.py`, `beneish_m.py` | Accounting red flags |
| **Momentum** | `momentum.py`, `earnings_revisions.py` | Price + estimate trend |
| **Sentiment** | `filing_sentiment.py`, `news_sentiment.py` | Filing tone, news polarity |
| **ETF** | `etf_verdict.py`, `etf_constituent_rollup.py` | ETF-specific path |
| **Risk** | `stress_test.py`, `adversarial.py`, `scenario.py` | Downside framing |
| **Narrative** | `narrative.py`, `thesis_builder.py` | Readable summary for the card |

### 2.5 Assumptions Researcher (Haiku pre-flight agent)

`services/api/app/engines/assumptions_researcher.py` — Level 3 of the assumption-calibration plan. Runs **before** the Lead Analyst loop to produce a structured research packet (growth / margins / exit multiple / WACC + rationales + citations) that seeds the agent's `run_overrides` dict.

- Model: `claude-haiku-4-5` (env: `ASSUMPTIONS_RESEARCHER_MODEL`)
- Gate flag: `ASSUMPTIONS_RESEARCHER_ENABLED=0` (off by default)
- **Not an agent loop** — single structured-output Haiku call, no tools, strict Pydantic-validated JSON
- 48h cache stored on `symbol_assumptions.research_packet_json` / `research_packet_at`; stale packets regenerate
- Context it reads (all local, no new provider calls): current Level-1 `symbol_assumptions` row, last filing sentiment, peer comps, consensus signals, sector GDP anchor

**Integration point.** `run_lead_analyst` at import time calls `research_assumptions(symbol)`; on success:

1. Packet is flattened via `packet_to_run_overrides()` into the shape `{field: {value, rationale, recorded_at, source: "researcher"}}` and used as the seed for the `run_overrides` dict the tool loop writes into.
2. Packet markdown is appended to the `calibration_context` block in the Lead Analyst system prompt, so the agent sees the researcher's rationales + citations before picking its first tool.

The agent can still further override via `propose_assumption_override` (Level 2). Source markers (`"researcher"` vs `"run_override"`) preserve traceability in the final verdict.

**Cost budget.** ~$0.02/symbol × ~500 active symbols × weekly refresh + occasional ad-hoc runs ≈ **$50–100/mo** at steady state.

### 2.6 Calibration feedback loop

`services/api/app/engines/assumption_calibration_feedback.py` — Level 4. Quarterly job (`CronTrigger(month="1,4,7,10", day=1, hour=5)`) regresses ~1-year-old calibrator predictions against realized growth (from `earnings_actuals`) and writes per-sector bias corrections to `assumption_bias_corrections`. The Level-1 calibrator subtracts the sector bias from raw growth_base before clipping when `CALIBRATION_FEEDBACK_ENABLED=1` and records `"bias_adjusted"` in `source_provenance`. Per-observation errors are clipped at ±50 pp and final sector bias is capped at ±10 pp; ≥3 samples per sector required.

### 2.7 Legacy debate (superseded)

`services/api/app/engines/debate_agent.py` is retained behind `ANALYST_ADVERSARIAL_DEBATE=1` as a cold fallback for the case where Lead Analyst fails to finalize. Scheduled for removal 2026-05-13 (4 incident-free weeks post-LA stability).

---

## 3. Assumptions

### 3.1 Environment flags (behavior switches)

| Flag | Default | Effect |
|---|---|---|
| `LEAD_ANALYST_ENABLED` | `1` | Use Lead Analyst v2 as primary |
| `LEAD_ANALYST_MODEL` | `claude-sonnet-4-20250514` | Model id |
| `LEAD_ANALYST_MAX_ITERATIONS` | `12` | Agent loop cap |
| `ANALYST_ADVERSARIAL_DEBATE` | `1` | Keep legacy 3-agent debate wired as cold fallback (removal target 2026-05-13) |
| `TRIGGER_PRICE_MOVE_PCT` | `10` | Re-analysis threshold on price |
| `TRIGGER_EARNINGS_WINDOW_DAYS` | `3` | Re-run window around earnings |
| `TRIGGER_ESTIMATE_REV_PCT` | `5` | Re-run on estimate revision |
| `ASSUMPTION_CALIBRATOR_ENABLED` | `0` | Level 1 — read/write per-symbol `symbol_assumptions` rows |
| `ASSUMPTION_OVERRIDE_TOOL_ENABLED` | `0` | Level 2 — expose `propose_assumption_override` to the Lead Analyst |
| `ASSUMPTIONS_RESEARCHER_ENABLED` | `0` | Level 3 — run the Haiku pre-flight packet before the agent loop |
| `ASSUMPTIONS_RESEARCHER_MODEL` | `claude-haiku-4-5` | Model id for the pre-flight researcher |
| `CALIBRATION_FEEDBACK_ENABLED` | `0` | Level 4 — apply `(sector, dimension)` bias corrections in the calibrator |

### 3.2 Default assumptions (with per-symbol calibration)

DCF inputs historically lived as module-level globals in `forward_model.py`. The assumption-calibration plan (see `services/api/app/engines/assumption_calibrator.py` and related) replaces them with a **4-level precedence ladder** so every input can be per-symbol, flag-gated, and overrideable mid-run.

**Precedence ladder** (highest wins) — resolved in `analyst_tools._handle_run_custom_dcf` before each `_project_scenario` call:

1. **`run_overrides`** (Level 2) — set by the Lead Analyst via `propose_assumption_override`, or pre-seeded by the researcher packet (Level 3). Gated by `ASSUMPTION_OVERRIDE_TOOL_ENABLED` and/or `ASSUMPTIONS_RESEARCHER_ENABLED`.
2. **Caller overrides** (`params["*_override"]`) — explicit kwargs passed to the tool handler. Used by custom UI callers and eval harnesses.
3. **Calibrated row** from `symbol_assumptions` (Level 1) — loaded via `_load_symbol_assumptions(symbol, region)`. Includes `growth_{base,bull,bear}`, `margin_{start,y5}`, `exit_multiple`, `terminal_growth`, `wacc_{beta,cost_of_debt}`, `confidence`, `source_provenance`. Gated by `ASSUMPTION_CALIBRATOR_ENABLED`. Optionally bias-adjusted by Level 4 when `CALIBRATION_FEEDBACK_ENABLED` (see §2.6).
4. **Module defaults** — the hardcoded values below. What ships when every flag is off.

**Module defaults** (the floor of the ladder — `forward_model.py` WACC constants near line 20; projection logic ~line 455–568):

- **Growth caps**: base 40% (line 479), bull 55% (line 480), bear range roughly −5% to 40% (not a single cap)
- **Margin expansion**: +100 bps/yr (`0.01`) over the 5-year projection window (lines 455, 465, 470)
- **Exit multiples (by company maturity, NOT by scenario)**: 18× for high-growth companies, 14× for mature (lines 565–568). There is no separate bear-case exit multiple.
- **Terminal growth**: 4.5% for high-growth (line 491); 2.5% for mature (line 495)
- **WACC inputs**: `WACC_RISK_FREE = 0.042` (4.2%, configurable via env) and `WACC_ERP = 0.055` (5.5% equity risk premium) at lines 20–21. Beta sourced from `symbol_enrichment` / `screen_results` / derived from volatility (lines 336–375).

The DCF result surfaces `assumptions_provenance: {growth_base: "run_override"|"researcher"|"calibrator"|"bias_adjusted"|"default", ...}` so the card is explainable — every input's origin is recorded.

In `analyst_tools.py`:

- **DCF reliability band**: `0.4 ≤ dcf_ratio ≤ 2.5` (line 660). Outside this band, the DCF is flagged as unreliable and the agent leans on comps/consensus.

### 3.3 Composite weights

`analyst.py:89-91` — deterministic composite fallback weights the scorecard dimensions like this:

- **0.50** Quality
- **0.30** Valuation
- **0.20** Risk

(Lead Analyst v2 doesn't use a fixed weighted blend — it vote-counts the 5 scorecard dimensions via the scorecard gate. These weights are the pre-LLM deterministic fallback path.)

### 3.4 Sector bypass rules

Lives in `analyst_tools.py`, not `forward_model.py`:

- **`_SECTOR_DCF_SKIP` set (line 90)** — sectors where DCF is suppressed: Financial Services, Banks, Insurance, Diversified Financials, Real Estate, REITs, Mortgage Finance (plus aliases "Financial", "Banking").
- **`_get_sector_methods()` (line 124)** — recommended alternative methods returned by `run_custom_dcf` when DCF is skipped:
  - Banks / financials → P/B vs ROE regression, Excess return model, Dividend discount, Forward P/E
  - REITs / real estate → P/FFO yield, NAV premium/discount, Dividend discount, EV/EBITDA
  - Insurance → P/B vs ROE, Combined ratio analysis, Dividend discount, Forward P/E
- When DCF is skipped the tool still computes forward P/E from consensus if available.
- **ETFs** bypass the Lead Analyst entirely — equity ETFs use a separate LLM verdict engine (`etf_verdict_engine.py`); bond/cash/alt ETFs use rule-based verdicts.

---

## 4. Process / Flow

### 4.1 Entry points

A single symbol can enter the pipeline three ways:

1. **Cold cache hit** — user opens the symbol; frontend calls `GET /analyst/research/{symbol}` → if stale/missing, trigger synchronous re-run (bounded by `data_freshness`).
2. **Scheduled sweep** — weekly `analyst` job iterates `coverage_universe`, backfills any symbol without a recent row in `analyst_research`.
3. **Event-driven** — `event_monitor` (15 min) writes to `market_events` (migration `v20260228_0034_market_events.py`); `event_driven_reanalysis` (6h) reads recent events and re-runs affected symbols. Note: there is no dedicated `reanalysis_triggers` queue table — the event table doubles as the trigger source.

### 4.2 Orchestration

`services/api/app/engines/pipeline_orchestrator.py::ensure_fresh(symbol)`:

```
ensure_fresh(symbol)
  → check data_freshness per domain (price, fundamentals, filings, sentiment)
  → fetch & upsert stale domains (providers § 1)
  → return consolidated packet
```

### 4.3 Analyst entry

`services/api/app/engines/analyst.py::run_analyst_latest(symbol)`:

```
run_analyst_latest(symbol)
  → ensure_fresh(symbol)
  → if LEAD_ANALYST_ENABLED:
        run_lead_analyst(symbol)         # agentic, 6-step sequence
    elif ANALYST_ADVERSARIAL_DEBATE:
        run_debate(symbol)               # legacy fallback
    else:
        run_deterministic_composite(symbol)
  → write_research(view, conviction, scorecard, thesis, target_range, checklist_json)
```

### 4.4 Persistence contract

`analyst_research` row written by `write_research`:

- `symbol`, `view` (POSITIVE/NEUTRAL/NEGATIVE), `conviction` (0–100)
- `scorecard` (valuation/quality/momentum/consensus/risk → 0–100 each)
- `target_range` (`target_low`, `target_base`, `target_high`)
- `upside_pct` (base target vs current)
- `thesis` (agent-written paragraph)
- `checklist_json` (sell_side_pt, sell_side_pt_low/high, key facts)
- `updated_at`

### 4.5 Frontend contract

Frontend (`apps/web/src/components/symbol/SymbolCard.tsx` + `useSymbolData`) reads `analyst_research` only. All downstream UI — verdict badge, upside, scorecard bars, scenario tiles — derives from these fields. This is the contract boundary: the backend can re-plumb engines freely as long as `analyst_research` schema stays stable.

---

## Appendix: Gaps & Cleanup

Known debt, captured separately so the live path above reads cleanly.

### Deprecated but coexistent

- **`debate_agent.py`** — superseded by Lead Analyst v2. Still wired behind `ANALYST_ADVERSARIAL_DEBATE=1` as cold fallback. **Removal target: 2026-05-13** (4 incident-free weeks post-LA stability).
- **Deterministic composite path** — pre-LLM fallback. Rarely exercised in production; worth auditing whether it's still reachable.
- **`analyst.py:v5` writes** — retired 2026-04-17; all historical rows backfilled to `lead_analyst:v1`. Read paths filter `model_version='lead_analyst:v1'` + 7-day run_ts cutoff.

### Inconsistent data

- **`symbol_lifecycle` table** — exists but is **empty in production**. Designed for tiered coverage (active_coverage / watching / passive). Current policy is "full Lead Analyst for all symbols," so the table is vestigial. Either populate or drop.
- **`valuation_rank`** — column on `analyst_research` populated by some paths but not all. Frontend does not yet consume it; backfill is safe to defer but should be made consistent.

### Freshness tracking

- **`data_freshness` vs `analyst_research.updated_at` mismatch** — they can drift when a re-analysis runs without a data refresh (e.g. manual trigger). Consider a single `analyst_run_id` FK linking both, so "what inputs were used for this card" is answerable.

### Coverage mechanics

- Coverage universe still relies on `coverage_universe` table because `symbol_lifecycle` is empty. Screener job is the source of truth. Document this in-code (currently implicit).

### Observability

- Lead Analyst tool-trace is logged but not queryable from the product. An admin page that shows "the 6-step sequence this card came from" would make verdicts explainable.
