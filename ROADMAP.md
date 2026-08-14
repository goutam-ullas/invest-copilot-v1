# Roadmap

*Last updated: 2026-08-03*

---

## Product Vision

**Dawo is "Claude Code + Bloomberg Terminal" for self-directed, non-professional investors** — Bloomberg's analytical horsepower without its learning curve. The AI plays the Bloomberg-operator role (knows the commands, reads the data, translates to plain language + visuals); the user asks, interacts with visuals (drag / click / slide / compare), and decides — never needing to know what "Beneish M-score" or "WACC" means. Five pillars: **legibility** (verdict-first, evidence-on-demand), **conversation + a working-surface whiteboard beside it** (single-focus, vetoable promotion — the accumulating-canvas grid was tried and deliberately dropped), **the file bridge** ("save to your world" — export to `.md`/`.pdf` + import/round-trip your own model), **trust** (a calibration track record an LLM structurally can't fake), and **evidence-aware experimentation** (bounded Strategy Lab workflows that expose assumptions, failure modes, and forward evidence rather than promising alpha). Full assessment: `.claude/plans/our-product-vision-is-memoized-bird.md`.

**Demand-gated milestones** (not a rigid plan):
- **M1 — legible, conversation-driven, on the web** ✅ (2026-06): verdict-first card redesign + universal `Jargon` glossary; single-focus conversation-driven working surface (`PanelCommandProvider` promote-whitelist + "open in panel" + pin strip); investment-memo export → `.md`/`.pdf` with citations; interactive valuation (re-blend methods / odds / per-scenario assumptions / NL "what if").
- **M2 — make it a tool you live in** ✅ (2026-06): file import as advisor context (`doc_context.py`) + round-trip diff (`compare_my_assumptions` reprices your edited model); persistent research workspaces (`workspace_engine.py`); per-symbol trust/track-record on the verdict (`compute_symbol_track_record` + `VerdictTrustLine`); onboarding first-wow (auto-populate the working surface + greeting); native iOS (`apps/mobile`, Expo/RN) merged + on the release track.
- **Agentic flagship** ✅ (2026-06): `run_research_plan` — the "Dawo does the multi-step analyst work" flow: one request → screen → fan-out persisted verdicts → portfolio-fit → conviction-weighted allocation + phased entry plan, with the work shown (`ResearchPlanCard`). Pro-gated, research-not-advice, no trade execution.
- **Agentic flagship** ✅ · **transactional emails** ✅ (hardened; operational: verify dawo.ai in Resend + flip `DIGEST_EMAIL_ENABLED`) · **programmatic access / MCP** ✅ (per-user API keys + stdio MCP server in `services/mcp-server`, gated to Pro).
- **Next** (demand-gated): **native iOS → action-surface parity → TestFlight/App Store** (the current focus) · **Strategy Lab Phase 0/1** (demand, compliance, evidence contract, and reproducible internal runs) · options-flow sentiment scoring (cheapest remaining signal) · content/SEO · the **Fund-Manager tier** ($299/mo: multi-portfolio, bulk research, PDF/CSV export, team seats) only after Strategy Lab and core portfolio workflows prove demand · social/ESG signals (need a data source first).

---

## Current State

- **Backend**: 193 engines, 162 migrations, 290+ test files. ETF verdict engine (Haiku for equity ETFs, rule-based for bond/cash/alt). Forward models, thesis management, earnings engine, portfolio intelligence — all running in production on Fly.io.
- **Analysis pipeline**: **Lead Analyst v2** (agentic Sonnet 4 loop, **23 tools**, 6-step scorecard gate) produces POSITIVE / NEUTRAL / NEGATIVE verdicts for all eligible symbols. Validated distribution 25/40/35. Event-driven refresh when material events occur (earnings, ≥10% price moves, new filings, estimate revisions, rating changes). Legacy `debate_agent.py` retained behind `ANALYST_ADVERSARIAL_DEBATE` as cold fallback — scheduled for removal 2026-05-13.
  - **Forward-looking pipeline (Phase 1–6.1, shipped 2026-04-18)**: symmetric bull/bear data extraction (`risk_factors_engine` + `opportunities_engine`), expected-value framework with probability×magnitude+peer_analog reasoning, base-rate anchored priors, probability-weighted scenarios, WACC risk-premium term-structure curve, segment-level DCF (FMP-fed), segment-aware stress, multi-quarter guidance trajectory, professional-parity finalize fields (`variant_perception`, `risk_reward_ratio`, `time_to_catalyst_days`).
- **Data freshness**: 15-minute intraday price polling (`market_price_intraday`, Polygon) during market hours. All symbol-research read paths gated on `model_version='lead_analyst:v1'` + 7-day run_ts cutoff (2026-04-17).
- **Frontend**: Screen-based layout — two top-level tabs (**Portfolio**, **Opportunities**) + single-symbol deep-dive — with CopilotPanel (Ask Dawo, left) + a conversation-driven working surface + ActionsPanel (right). Verdict-first cards, file import/export, persistent workspaces, per-symbol trust line. Streaming chat with Dawo. Deployed on Vercel. **Surfaces**: responsive web (live) + native iOS (`apps/mobile`, Expo/RN — simulator-grade, on the release track).
- **Pricing**: 2-tier (Starter free / Pro $19/mo) with usage tracking, rate limiting, and "show don't hide" upgrade nudges everywhere.
- **Data coverage**: S&P 500 (full), Russell 1000 (mostly), Russell 2000 (degraded). Demand-driven pipeline refreshes holdings daily. Lead Analyst coverage live at 95/97 eligible symbols (98%). Segment data populated for 94 symbols (FMP segmentation), 4-quarter transcript history backfilled for 94 symbols.
- **Strategy Lab foundation**: Portfolio strategy, stress-test/all, Monte Carlo, historical replay, research workspaces, and track-along primitives exist. A user-facing Strategy Lab is not yet launched; the evidence-state, data-manifest, immutable-run, and forward-track contracts are the next build gate.

---

## Completed Sprints

### Sprint 1 — Chat-First Foundation
- AppShell with chat + artifact panel layout
- ChatProvider with streaming, session management, keyword → artifact detection
- 5 initial artifact cards (Portfolio Summary, Stock Research, Daily Brief, Portfolio Review, Contribution)
- VizPanel left sidebar with portfolio summary and navigation
- Quick actions, conversation history, CSV portfolio upload via drag-and-drop
- Broker connect (Plaid + Schwab OAuth)

### Sprint 2 — Multi-Asset UI + Automation Engines
**Frontend:**
- GoalCard, ActionQueueCard, deep research tabs in StockResearchCard
- VizPanel enrichment (alerts, portfolio metrics, top ideas)
- Landing page consolidation, pricing page redesign

**Backend:**
- Action loop engine (buy/sell/rebalance recommendations with urgency scoring)
- Portfolio new-money allocator (contribution-first recommendations)
- Investment goals engine (goal tracking, retirement planning)
- Portfolio X-ray enhancements (geography, themes, drift detection, ETF breakdown)
- ETF reference table (metadata for X-ray decomposition)
- Advisor insights engine (proactive daily alerts)
- 7 CI test failures fixed (monkeypatch chain for migrations runner)

### Sprint 3 — Panels-First Layout Inversion
- Layout flipped to screen-based: CopilotPanel (left) + Content Zone (center) + ActionsPanel (right)
- Hash routing: `#` = Portfolio, `#strategy` = Analysis, `#research` = Research
- SlideOver system for Research, HoldingDetail, BrokerConnect, GoalForm
- CsvUploadModal for holdings + transaction history import

### Sprint 4 — Data Quality + Symbol Lifecycle ✅
- Forensic cap on conviction (high Beneish → max HOLD)
- Evidence floor (insufficient data → NEUTRAL, not confident BUY)
- Centralized symbol enrichment layer (single source of truth for per-symbol metadata)
- Factor profile scoring with proper beta + fundamentals fallback
- Deep analysis quota tightening — plugged all Starter leakage holes

### Sprint 5 — Billing + Plan Gating ✅
- user_subscriptions table + billing engine (Stripe integration)
- Plan gating middleware (route-level tier checks, `require_plan("pro")`)
- UpgradeGate component (blur+modal with 30+ feature definitions)
- Unified symbol lifecycle (INDEXED→TRACKED→COVERED→DEEP_COVERED) replacing 3 overlapping systems
- "Show don't hide" upgrade nudges everywhere — blurred previews, lock icons, upgrade CTAs
- Deep coverage column visible for all users (lock icons for Starter, toggles for Pro)
- StockResearchCard DeepSections detect 403 → "Available on Pro plan" instead of error

### Sprint 6 — ETF Verdicts ✅
- ETF verdict engine: LLM verdicts (Haiku) for equity ETFs, rule-based for bond/cash/alt ETFs
- Analyst routing: ETFs detected via classify_asset_type() before eligibility check, routed to verdict engine
- Verdicts persist to analyst_research (unified research cards) + etf_analysis (verdict columns)
- Routes: GET /etf-verdict/{symbol}, POST /ops/etf-verdict/run
- Pipeline cap audit: raised 10 caps across scheduler, analyst, routes, coverage_slots

### Sprint 7 — Lead Analyst v2 + Model-Version Gating ✅
- Lead Analyst agentic Sonnet loop (`lead_analyst.py`) with 10 tools, 6-step mandatory sequence, authoritative scorecard gate. Replaces the 3-agent debate as the primary analysis path.
- Output labels changed to POSITIVE / NEUTRAL / NEGATIVE (was BUY/HOLD/SELL). Validated distribution 25/40/35 (was 0/80/20).
- `finalize_symbol_decision` accepts `authoritative_view` / `authoritative_conviction` — stops the deterministic re-derivation that was flipping ~60% of LA verdicts. 137 historical rows backfilled from `checklist_json.debate.verdict`.
- Model-version & 7-day freshness gate on all symbol-research routes: `get_research`, `get_ideas_today`, `enrich_holdings` fallback, Opportunities pipeline.
- Retired legacy `analyst.py:v5` writes and deprecated `lead_analyst:v2` rows (45 rows backfilled to `v1`).
- Intraday price polling (`market_price_intraday`, 15-min Polygon during market hours) powering event-driven reanalysis with 4-hour dedup guard.
- Scheduler retuned: daily screener, weekly ETF verdicts, staggered 6h jobs, retention cleanup, intraday polling job.
- Health check script `check_scheduler_health.py` expanded to 12 checks (adds `la_coverage` ≥80% target and `legacy_analyst_rows` warning).
- A/B harness for Opus 4.7 vs Sonnet 4 (`scripts/ab_test_lead_analyst.py`) — decision pending run results.

### Sprint 8 — Forward-Looking Pipeline (Phase 1–6.1) ✅
*Shipped 2026-04-18, commits `d76b1ed3` → `333f8b5a`. Closes the structural bear-bias identified in the first clean nightly run (11/43/46 vs the 25/40/35 baseline) and brings the analyst pipeline up to professional-parity sell-side framing.*

**Phase 1 — symmetric bull/bear prompts.** `bull_champion` tool added as the bull counterpart to `adversarial_challenge`. LA system prompt mandates both challengers in the 7-step sequence. `assumptions_researcher` rules rewritten from 8 mandatory bear / 1 optional bull to ~7 bear / 9 bull. `analyst_endorsements` field added to transcript extraction (mirror of `qna_concerns`). Result: 11/43/46 → 20/48/32 (POSITIVE doubled, NEGATIVE almost halved).

**Phase 2 — opportunities data engine.** New `opportunities_engine.py` extracts 5 forward-looking opportunity categories (technology / regulatory / market / demand / competitive) + `disruption_winner` flag from Item 7 MD&A + Item 1 Business via Haiku. New `filing_opportunities` table (migration 0105). 58 symbols extracted; 35 flagged disruption_winner.

**Phase 3 — scorecard + revision momentum.** 6th scorecard dimension `optionality` added with symmetric bull logic. Vote thresholds scaled 5→6. Revision momentum wired via existing `estimate_revisions` table — no migration needed.

**Phase 4 — expected-value framework.** Extraction schemas for risks + opportunities enriched with `probability_band`, `magnitude_band`, `segment_affected`, `peer_analog`, `consensus_priced_in`, `time_horizon` fields. Mechanical `±N bps` rules in `assumptions_researcher` replaced with an EV table (probability × magnitude → bps starting points) + consensus-delta suppression + WACC risk-premium plumbing. Removes 6 of the 8 structural problems (sector calibration, materiality differentiation, baseline awareness, driver decomposition, probability separation, consensus-ignorance) flagged as professional-analyst gaps.

**Phase 5 — segment DCF, base rates, probability weights, tornado.** `segment_model` tool wired into mandatory flow when `segment_affected` signals present. `RISK_BASE_RATES` / `OPPORTUNITY_BASE_RATES` per-category priors cap probability calibration. `ScenarioProbabilities` (bull/base/bear weights) added to `AssumptionsPacket`; DCF blend uses these weights + emits `expected_price`. New `run_tornado_analysis` tool ranks per-assumption sensitivity for conviction calibration.

**Phase 5.5 — professional-parity quick wins.** `finalize_report` now requires `variant_perception` (what consensus misses) + carries `risk_reward_ratio` (computed from bull/base/bear vs current price) + `time_to_catalyst_days`. New `run_reverse_dcf` tool back-solves market-implied growth and compares to consensus. New helpers `get_upcoming_catalysts` (reads `earnings_calendar`) and `get_guidance_track_record` (reads `earnings_actuals` for beat/met/miss credibility).

**Phase 6 — pre-batch infrastructure.** Tool diagnostics (`run_tornado_analysis`, `run_scenario_stress`, `run_reverse_dcf`) persist into `analyst_research.thesis_json.checklist`. Deterministic consensus-delta annotator marks risk/opportunity items as `_skipped_due_to_consensus=True` upstream of the LLM. Finnhub `/calendar/earnings` date-range bug fixed (the symptom: stale earnings calendar across the universe). `get_guidance_track_record` swapped to read from the populated `earnings_actuals` table (1440 rows / 182 symbols vs the empty `earnings_events.actual_json`).

**Phase 6.1 — structural depth (4 sub-PRs).**
- *6.1a*: `company_segments` table (migration 0107) populated from FMP `/stable/revenue-product-segmentation` + `-geographic-segmentation`. New `segment_engine.py` + new `job_segments_refresh` (Sun 03:50 UTC). `segment_model` tool gains `auto_seed=True` default — pulls per-segment revenue + computes per-segment historical CAGR + uses consolidated company margin as baseline. *Architectural pivot from plan: the original design called for XBRL-primary; SEC `/api/xbrl/companyfacts/CIK*.json` was found to flatten facts WITHOUT dimensions, so we pivoted to FMP segmentation endpoints (free tier, structured, verified live on UBER returning Mobility/Delivery/Freight + 4 geo segments).* 6,806 segment rows / 94 symbols backfilled.
- *6.1d*: `_handle_run_scenario_stress` accepts `segment` field per scenario; deltas attribute to `fraction_of_revenue × delta` (a 5% growth cut to a 30%-of-rev segment shows up as a 1.5% aggregate cut). Falls back to aggregate stress with `available_segments` listed in attribution metadata when segment name unmatched.
- *6.1e*: `wacc_risk_premium_curve: list[int]` per-year array (e.g. `[75, 50, 25, 0, 0]` for decaying regulatory overhang) added to `run_custom_dcf` + `_project_scenario`. Backward-compat with the scalar `wacc_risk_premium_bps`. Tapered curves price higher than equivalent flat-mean (terminal-year discount effect).
- *6.1f*: `get_guidance_trajectory(symbol, n=4)` reads multi-quarter `forward_guidance.revenue_direction` from `earnings_transcript_signals`; classifies `durable_raise` / `durable_cut` / `mixed` / `insufficient`. New mandatory researcher rule adds ±50 bps additive on top of the per-quarter rule for durable patterns. `scripts/backfill_transcripts.py` walks API Ninjas back 4 quarters per symbol; 115 rows / 94 symbols backfilled.

**UBER smoke verifies the full Phase 6.1 stack:** thesis explicitly contrasts segment DCF ($117.77, 68% upside) against aggregate DCF ($77.26, 10% upside); `variant_perception` calls out *"Street consensus appears focused on aggregate growth metrics (9.5% revenue CAGR) while underweighting segment-specific value drivers"*. `time_to_catalyst_days=18` (Finnhub fix), `risk_reward_ratio=1.4`, `reverse_dcf` block populated, segment auto_seed fired.

**Deferred to Phase 6.2+** (blocked on 12+ months of `analyst_predictions` outcome history): empirical scenario-probability calibration via Brier score + Platt scaling; empirical risk/opportunity base-rate tables; outcome-labeling infrastructure. Per-segment EBITDA margin (FMP only emits revenue) and the Haiku Item 7 segment_parser (XBRL-gap fallback) also deferred to 6.2+.

---

## Pending Sprints

### Sprint 8 — Polish for Pilot
**Goal**: First 10 paying users

**Backend:**
- [ ] Surface advisor insights in current UI (backend generates daily insights — earnings, thesis changes, portfolio pulse — but orphaned TodayScreen/DailyBriefCard are not in current layout; need to integrate into AnalysisTerminal or PortfolioScreen)
- [ ] Retire `debate_agent.py` (target 2026-05-13 — 4 incident-free weeks post Lead Analyst)

**Frontend:**
- [ ] Chat streaming quality (typing indicator, error retry)
- [x] Mobile UX polish (responsive web verified at 375px; WorkspaceSwitcher viewport-clamped — 2026-06-07)
- [ ] Error states and loading skeletons across all cards
- [x] First-run guided experience (M2.4 first-wow: working surface auto-populates with the user's portfolio + greeting — 2026-06-07)

### Native iOS — on the release track (decided 2026-06-07, M2.5)
`apps/mobile` (Expo/RN, 7 feature phases) merged to main `d31d8752`. Monorepo: `apps/web` standalone, `apps/mobile` + `packages/*` are workspaces.
- [x] Merge `mobile/rn-port` → main (web build verified untouched)
- [ ] Action / simulation surfaces (ActionsPanel + SlideOver parity with web)
- [ ] Settings screen + broker-connect flow
- [ ] EAS signed build → TestFlight (internal)
- [ ] App Store submission + review

### Sprint 9 — Fund Manager Plan
**Goal**: $299/mo professional tier

**Backend:**
- [ ] Multi-portfolio support (client portfolios)
- [ ] Bulk research (analyze 50+ stocks in batch)
- [ ] Custom screening criteria per user
- [ ] Team seats (5-seat plan with shared coverage)
- [ ] API access for programmatic research

**Frontend:**
- [ ] Client portfolio dashboard
- [ ] Export to PDF/CSV
- [ ] Team management UI

### Strategy Lab — gated product bet
**Goal**: extend portfolio intelligence into an evidence-aware strategy research workflow without becoming a retail trading or performance-marketing platform.

**Phase 0 — Demand and compliance proof:** interview target users, run a concierge fit/failure workflow on existing analysis primitives, define the bounded strategy grammar, and obtain counsel review.

**Phase 1 — Internal foundation:** add versioned strategy definitions, experiment records, data manifests, evidence states, immutable run history, and reproducibility tests. Keep this private until the calculation and provenance contract is sound.

**Phase 2 — Private beta:** release portfolio fit, stress, baseline comparison, limited variants, and "not testable" outcomes to a small invite-only cohort. Measure decision quality, evidence comprehension, repeat use, and compute cost.

**Phase 3 — Forward Lab:** seal paper target weights/predictions and monitor 30/90/180-day review points. The forward record is observational and private; it is not actual managed performance.

**Launch gate:** do not make Strategy Lab broadly available until demand, evidence comprehension, reproducibility, compute economics, and compliance gates in [`docs/product/strategy_lab_adversarial_review.md`](docs/product/strategy_lab_adversarial_review.md) pass.

---

## Long-Term Vision

### Horizon 1 — Portfolio Decision Layer (now → 3 months)
Self-directed investors get portfolio intelligence + new-money allocation, with Strategy Lab tested as a gated extension. Ship the core action surfaces, acquire the first 100 users, and validate the lab with a private cohort. Success: users identify non-obvious insights, make clearer contribution decisions, and return to review evidence rather than chase headline returns.

### Horizon 2 — Fund Manager OS (6–12 months)
Professional tier with multi-portfolio, bulk research, API access, team seats, white-label reports, and eventually private team strategy workspaces. Target: 20 fund manager accounts, subject to demand and compliance gates.

### Horizon 3 — Category Leadership (12–18 months)
Alternative data integration (satellite, job postings), multi-analyst committee (specialist Lead Analysts per sector), India region (NSE/BSE), real-time thesis updates on material 8-K filings, learned confidence model, portfolio optimizer.

### Horizon 4 — Investment Network (18+ months)
Fund managers raise capital from investors on-platform. Requires: 50+ verified fund managers, FCA/SEC regulatory framework, custody/settlement partner. Platform fee on AUM raised.

---

## Non-Goals

- Stock picks as the core product (research supports portfolio decisions)
- Buy/sell price targets as primary output
- Broad AI advisor / open-ended chatbot as the main product
- Day trading signals or technical analysis
- Cryptocurrency coverage
- Trading automation
- Social/community features
- Daily news / market recap product
- Alert spam
- Open-ended code/Pine backtesting, public performance leaderboards, strategy copy/follow, or automated execution
- Premature network/marketplace features before regulatory framework
