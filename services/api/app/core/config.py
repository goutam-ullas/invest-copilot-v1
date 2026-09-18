# app/core/config.py
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # Core
    NEON_CONN_STR: str = os.getenv("NEON_CONN_STR", "")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_ORGANIZATION: str = os.getenv(
        "OPENAI_ORGANIZATION", os.getenv("OPENAI_ORG_ID", ""))
    OPENAI_PROJECT: str = os.getenv(
        "OPENAI_PROJECT", os.getenv("OPENAI_PROJECT_ID", ""))
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")

    # Optional external data
    SEC_API_KEY: str = os.getenv("SEC_API_KEY", "")
    MARKETAUX_API_TOKEN: str = os.getenv("MARKETAUX_API_TOKEN", "")
    FINNHUB_API_KEY: str = os.getenv("FINNHUB_API_KEY", "")
    ALPHAVANTAGE_API_KEY: str = os.getenv("ALPHAVANTAGE_API_KEY", "")
    # Polygon rebranded to Massive for a period; keep both env names supported.
    POLYGON_API_KEY: str = os.getenv("POLYGON_API_KEY", os.getenv("MASSIVE_API_KEY", ""))
    FMP_API_KEY: str = os.getenv("FMP_API_KEY", "")
    # Top-down Phase 1 — macro outlook engine (FRED + FOMC SEP + GDPNow + SPF + CBO).
    FRED_API_KEY: str = os.getenv("FRED_API_KEY", "")
    # Ornn Compute Price Index (watch series gpu_rental_h100_hourly). Optional:
    # the public tier serves H100 SXM for the trailing three months without a key.
    ORNN_API_KEY: str = os.getenv("ORNN_API_KEY", "")
    # B3.b — energy macro panel (Baker Hughes / EIA / OPEC). EIA needs a free
    # key (https://www.eia.gov/opendata/register.php, 5000 req/hr); without
    # one the engine still surfaces Baker Hughes + OPEC.
    EIA_API_KEY: str = os.getenv("EIA_API_KEY", "")
    ENERGY_MACRO_ENGINE_ENABLED: bool = os.getenv("ENERGY_MACRO_ENGINE_ENABLED", "false").lower() in {"1", "true", "yes"}
    # B3.a — guidance consistency engine (track record of guide vs outturn).
    # No external calls / LLM cost; reads earnings_transcript_signals +
    # earnings_actuals. Default OFF until empirically validated.
    GUIDANCE_CONSISTENCY_ENABLED: bool = os.getenv("GUIDANCE_CONSISTENCY_ENABLED", "false").lower() in {"1", "true", "yes"}
    # B3.c Phase 1 — trafilatura article-text extractor. Sweeps recent
    # news_articles_raw rows whose body_excerpt < 500 chars and fetches
    # the URL to extract the article body, persisting it to `full_text`.
    # Free (no API key), capped per-run for bandwidth. Default OFF.
    ARTICLE_EXTRACT_ENABLED: bool = os.getenv("ARTICLE_EXTRACT_ENABLED", "false").lower() in {"1", "true", "yes"}
    ARTICLE_EXTRACT_MAX_PER_RUN: int = int(os.getenv("ARTICLE_EXTRACT_MAX_PER_RUN", "500"))
    # B3.c Phase 3a — Playwright + subscriber-cookie fallback when the
    # public-HTTP path returns < 500 chars and the URL is from a known
    # paywalled publisher (wsj.com / bloomberg.com). Requires Playwright
    # + Chromium installed on the worker image AND the per-publisher
    # cookie env vars (BLOOMBERG_COOKIE_JSON / WSJ_COOKIE_JSON) set.
    # Default OFF.
    BROWSER_EXTRACT_ENABLED: bool = os.getenv("BROWSER_EXTRACT_ENABLED", "false").lower() in {"1", "true", "yes"}
    BROWSER_EXTRACT_MAX_PER_RUN: int = int(os.getenv("BROWSER_EXTRACT_MAX_PER_RUN", "100"))
    # Evidence Ledger v2 — per-claim citable evidence ledger with verbatim
    # excerpts + concrete datapoints + working deep links, threaded into the
    # narrative composer so every material claim cites a rich source card.
    # Additive + default OFF: new analyses get the upgraded ledger; the API +
    # UI degrade gracefully to the legacy citation pool / pills for rows that
    # predate it. See app/engines/evidence_ledger.py.
    EVIDENCE_LEDGER_V2_ENABLED: bool = os.getenv("EVIDENCE_LEDGER_V2_ENABLED", "false").lower() in {"1", "true", "yes"}
    # Price-chart event annotations — dated markers (earnings/rating/filing/
    # news/regulatory) overlaid on the symbol price chart. Read-only over
    # existing tables; safe-on. See app/engines/symbol_events.py.
    SYMBOL_EVENTS_ENABLED: bool = os.getenv("SYMBOL_EVENTS_ENABLED", "1").lower() in {"1", "true", "yes"}
    MACRO_OUTLOOK_ENABLED: bool = os.getenv("MACRO_OUTLOOK_ENABLED", "false").lower() in {"1", "true", "yes"}
    # Expectations Engine Phase 0 — forward-only forecast ledger (ship-dark).
    # XE_BASELINES_ENABLED: nightly frozen-baseline forecast publication.
    # XE_FORECAST_RESOLUTION_ENABLED: nightly proper-scoring resolution.
    # XE_INCUMBENT_LEDGER_ENABLED: sweep lead_analyst:v1 verdicts into the ledger.
    # All default OFF; the engines read the same env vars at call time.
    XE_BASELINES_ENABLED: bool = os.getenv("XE_BASELINES_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_FORECAST_RESOLUTION_ENABLED: bool = os.getenv("XE_FORECAST_RESOLUTION_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_INCUMBENT_LEDGER_ENABLED: bool = os.getenv("XE_INCUMBENT_LEDGER_ENABLED", "0").lower() in {"1", "true", "yes"}
    # E0.3 (Sprint 0 harness hardening) — multi-horizon + fundamental-path
    # ledger journaling.
    # XE_LEDGER_HORIZONS: comma-separated price_quantiles horizons (days) the
    #   engine journals per run. Default "365" == today's single 365d row
    #   (byte-identical). Flip to "90,180,365" at deploy to start the faster
    #   forward feedback loops — never as a code default.
    # XE_LEDGER_FUNDAMENTAL_PATH: journal per-run fundamental_path ledger rows
    #   (absolute EPS + revenue forward-quarter quantiles, resolver-ready) —
    #   quarterly resolution at earnings prints instead of waiting 365d.
    #   Ship-dark, default OFF.
    XE_LEDGER_HORIZONS: str = os.getenv("XE_LEDGER_HORIZONS", "365")
    XE_LEDGER_FUNDAMENTAL_PATH: bool = os.getenv("XE_LEDGER_FUNDAMENTAL_PATH", "0").lower() in {"1", "true", "yes"}
    # Expectations Engine Phase 1 — base-rate library (ship-dark).
    # XE_BASE_RATES_ENABLED: nightly cohort recompute from deep company_facts.
    # XE_IMPLIED_BRIEF: render the implied-expectations block into the LA quant
    #   briefing as read-only context. DEFAULT ON as of 2026-08-27.
    #
    #   The engine that answers "what is the price already assuming, and has
    #   that ever happened?" was built, deployed and never handed to the
    #   analyst — so the analyst valued each company from scratch and only met
    #   the price at the end. Turning it on is what makes the expectations read
    #   part of the analysis rather than a shelved capability. Pure Python, no
    #   LLM cost, read-only: it cannot change a number the LA produces, only
    #   what the LA knows while producing it.
    XE_BASE_RATES_ENABLED: bool = os.getenv("XE_BASE_RATES_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_IMPLIED_BRIEF: bool = os.getenv("XE_IMPLIED_BRIEF", "1").lower() in {"1", "true", "yes"}
    # Expectations Engine Phase 2 — deterministic (prior-only, zero-LLM)
    # valuation spine (ship-dark).
    # XE_PRIOR_SPINE_ENABLED: gates the prior-assembler → Monte-Carlo DCF
    #   distribution batch runner + the ledger write of the prior-only seat
    #   (model_version='baseline:prior:v1'). The per-symbol read functions
    #   (assemble_prior / run_dcf_distribution) are pure + safe-on; the flag
    #   only gates the batch persistence path.
    # XE_PRIOR_SPINE_N_DRAWS: Monte-Carlo draw count (determinism is by seed,
    #   not draw count; larger = smoother quantiles at higher cost).
    XE_PRIOR_SPINE_ENABLED: bool = os.getenv("XE_PRIOR_SPINE_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_PRIOR_SPINE_N_DRAWS: int = int(os.getenv("XE_PRIOR_SPINE_N_DRAWS", "2000"))
    # Expectations Engine Phase 3 (PR-3.1 / PR-3.2) — LLM grader SUBSTRATE.
    # XE_BLIND_PACKS_ENABLED: gates the blind-evidence-pack BATCH persistence
    #   path (writes evidence_packs rows). build_pack() itself is pure + safe-on;
    #   the anti-leakage linter always runs regardless of the flag.
    # XE_EVIDENCE_RETRIEVAL_ENABLED: gates the Haiku query-gen + dated-snippet
    #   distillation inside a blind pack. Off → the pack carries no LLM-retrieved
    #   snippets (deterministic filing/news snippets only). One single-shot Haiku
    #   completion per pack; degrades to empty on any failure.
    # XE_EVIDENCE_RETRIEVAL_MODEL: model id for the retrieval query-gen. Default
    #   is Haiku (cheap, ship-dark). Set a HIGHER-TIER model (e.g. Sonnet) via the
    #   env at deploy for the Track-B1 evidence-quality lever — a better query-gen
    #   model yields a richer/more on-target snippet substrate that every
    #   price-blind seat conditions on. The default is deliberately NOT bumped so
    #   the higher tier is an opt-in deploy decision, not baked in.
    #   NOTE: there is NO XE_CLAIM_TYPER_MODEL knob — claim_typer.py is PURE
    #   normalization (zero LLM: it reads already-extracted rows and emits typed
    #   claims deterministically), so it has no model to configure. If the typer
    #   ever gains an LLM-assisted typing path, add the knob at that point.
    # XE_EVIDENCE_RETRIEVAL_TOP_N: how many distilled snippets the retriever
    #   returns into a pack (build_pack's top_n_snippets default). Default 10 —
    #   UNCHANGED, so ship-dark pack width is identical. Raising this at deploy is
    #   a MODEST breadth widening: every extra snippet still flows through the
    #   full firewall (retrieval._scrub_snippet + spot-proximity redaction, then
    #   build_pack's _blind_pack_lint over the whole evidence block) before any
    #   seat consumes it — a wider pack cannot bypass the leak-check.
    # XE_CLAIM_TYPER_ENABLED: gates the claim_typer BATCH persistence path
    #   (writes evidence_claims rows). type_claims() itself is pure + safe-on.
    XE_BLIND_PACKS_ENABLED: bool = os.getenv("XE_BLIND_PACKS_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_EVIDENCE_RETRIEVAL_ENABLED: bool = os.getenv("XE_EVIDENCE_RETRIEVAL_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_EVIDENCE_RETRIEVAL_MODEL: str = os.getenv("XE_EVIDENCE_RETRIEVAL_MODEL", "claude-haiku-4-5")
    XE_EVIDENCE_RETRIEVAL_TOP_N: int = int(os.getenv("XE_EVIDENCE_RETRIEVAL_TOP_N", "10"))
    XE_CLAIM_TYPER_ENABLED: bool = os.getenv("XE_CLAIM_TYPER_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_PACK_SPOT_BAND: fractional band (±band × spot) for the blind-pack
    #   spot-proximity redactor — any numeric token in a snippet within this
    #   band of the symbol's spot is redacted (catches bare/comma/FX prices +
    #   multiple-implied prices that resolve near spot). Over-redaction is safe.
    XE_PACK_SPOT_BAND: float = float(os.getenv("XE_PACK_SPOT_BAND", "0.30"))
    # Expectations Engine Phase 3 (PR-3.3) — price-blind grader SEATS.
    # XE_SEATS_ENABLED: gates the grader-seat BATCH persistence path
    #   (writes forecast_seat_outputs rows). The per-seat run functions are pure
    #   + safe-on (they never see a price and can never emit one); the flag only
    #   gates the batch persistence path. Default OFF (ship-dark).
    # XE_PACK_LEAK_CHECK_ENABLED: the Stage-B Haiku leak-check backstop — a
    #   cheap single-shot that reads a blind pack and returns any price/target/
    #   valuation number that survived the regex firewall. Run BEFORE any LLM
    #   seat consumes a pack; flagged tokens are redacted (or the LLM seats
    #   abstain for that symbol). Default ON when the seat engine runs, but the
    #   whole seat path is dark, so it never fires in prod until a seat runs.
    #   Degrades to "pass" only if Haiku is unavailable (logged).
    XE_SEATS_ENABLED: bool = os.getenv("XE_SEATS_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_PACK_LEAK_CHECK_ENABLED: bool = os.getenv("XE_PACK_LEAK_CHECK_ENABLED", "1").lower() in {"1", "true", "yes"}
    # Per-seat model ids. Two Sonnet personas share XE_SEAT_SONNET_MODEL (they
    # differ only in persona prompt); the outside-view + leak-check seats share
    # XE_SEAT_HAIKU_MODEL; the cross-family seat uses XE_SEAT_CROSS_MODEL
    # (OpenAI). Resolve via env — never hardcode a retired id at a call site.
    XE_SEAT_SONNET_MODEL: str = os.getenv("XE_SEAT_SONNET_MODEL", "claude-sonnet-5")
    XE_SEAT_HAIKU_MODEL: str = os.getenv("XE_SEAT_HAIKU_MODEL", "claude-haiku-4-5-20251001")
    XE_SEAT_CROSS_MODEL: str = os.getenv("XE_SEAT_CROSS_MODEL", "gpt-5.2")
    # XE_SEAT_FRONTIER_*: the frontier grader seat — a DIVERSE, SHADOWING 5th
    #   seat (integrative senior-generalist lens) appended to the roster ONLY when
    #   XE_SEAT_FRONTIER_ENABLED is on. It NEVER replaces an existing seat; the
    #   roster is the 4 base seats by default and becomes 5 (additive) when the
    #   flag is set. Still price-blind (inherits _BLIND_CONTRACT via
    #   _run_llm_seat). Default OFF (ship-dark).
    XE_SEAT_FRONTIER_ENABLED: bool = os.getenv("XE_SEAT_FRONTIER_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_SEAT_FRONTIER_MODEL: str = os.getenv("XE_SEAT_FRONTIER_MODEL", "claude-opus-4-8")
    XE_PACK_LEAK_CHECK_MODEL: str = os.getenv("XE_PACK_LEAK_CHECK_MODEL", "claude-haiku-4-5-20251001")
    # XE_ENGINE_ENABLED (PR-3.5): gates the Expectations-Engine pipeline
    #   orchestrator (expectations_pipeline.run_symbol) BATCH persistence path.
    #   With this ON but XE_ENGINE_WRITE_COMPAT OFF (the burn-in posture), the
    #   engine writes ONLY forecast_ledger + forecast_distributions (the scoreable
    #   burn-in scoreboard) — NO analyst_research, NO analyst_rankings. The
    #   per-symbol run is pure + safe-on; only the batch persistence is flag-gated.
    XE_ENGINE_ENABLED: bool = os.getenv("XE_ENGINE_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_ENGINE_WRITE_COMPAT (PR-3.5): the ship-dark CUTOVER gate for BOTH compat
    #   writes (analyst_research AND analyst_rankings). Default OFF even when the
    #   engine runs.
    #
    #   NEITHER table is safely model-version-isolated at the READ path: SEVEN
    #   live analyst_research readers select the FRESHEST row (run_ts DESC /
    #   DISTINCT ON) with NO model_version filter — advisor chat ground-truth
    #   (advisor.py), the copilot stress/Monte-Carlo signals + valuation_deep_dive
    #   (copilot_tools.py), enrich_holdings' fallback (portfolio_research_signals),
    #   portfolio_rebalance, reanalysis_triggers, analysis_eligibility, and
    #   shared_news_event_analyst — and analyst_rankings has no model_version
    #   column at all. So an UNGATED compat write (run_ts=now → freshest) would
    #   HIJACK all those live surfaces the moment burn-in is enabled — the exact
    #   "silent cutover" the ship-dark contract forbids.
    #
    #   Burn-in (XE_ENGINE_ENABLED=1, XE_ENGINE_WRITE_COMPAT=0): ledger +
    #   distributions only (the resolver scores those; nothing user-facing is fed
    #   the uncalibrated cold-start verdict). The compat rows exist ONLY to render
    #   the new engine at cutover, so withholding them during burn-in loses
    #   nothing. At CUTOVER: flip XE_ENGINE_WRITE_COMPAT=1 TOGETHER WITH pointing
    #   the read paths at expectations_engine:v1 — a single deliberate step.
    XE_ENGINE_WRITE_COMPAT: bool = os.getenv("XE_ENGINE_WRITE_COMPAT", "0").lower() in {"1", "true", "yes"}
    # XE_READ_PREFER_ENGINE — the single, REVERSIBLE read-path cutover switch.
    #   Default OFF. All analyst_research/analyst_rankings readers consult
    #   app.engines.expectations.read_pref at query-build time:
    #     OFF (ship-dark / today): allowlist readers serve ONLY lead_analyst:v1;
    #       the two denylist readers (advisor chat, enrich_holdings fallback) keep
    #       EXCLUDING expectations_engine:v1 compat rows. Byte-identical to the
    #       pre-cutover behavior — so shipping the repoint code changes nothing.
    #     ON (cutover): readers accept BOTH lead_analyst:v1 + expectations_engine:v1
    #       and PREFER the engine row per symbol (fall back to LA when no engine
    #       row); denylist readers drop the exclusion; ensure_analysis_for_click
    #       enqueues an engine run instead of an LA run. Because it reads the env
    #       per query, flipping the Fly secret cuts over (and back) with NO redeploy.
    #   Flip TOGETHER WITH XE_ENGINE_WRITE_COMPAT=1 (so engine rows exist to serve)
    #   and NEXT_PUBLIC_XE_BRIEF=1 (frontend). This is the master rollback lever.
    XE_READ_PREFER_ENGINE: bool = os.getenv("XE_READ_PREFER_ENGINE", "1").lower() in {"1", "true", "yes"}
    # XE_ENGINE_BURNIN_NIGHTLY_ENABLED — fires the nightly burn-in cron
    #   (job_expectations_burnin_nightly) over XE_ENGINE_BURNIN_TIER. Default OFF.
    #   This gates only the CRON; the batch it runs still no-ops unless
    #   XE_ENGINE_ENABLED=1 (the persist master switch). The burn-in soak plan is
    #   BREADTH-FIRST: run the phased full-universe sweep manually
    #   (scripts/run_expectations_batch.py --all --phase-size=N) to shake out
    #   symbol/sector degeneracy, THEN turn this on for ~1 week to prove the
    #   unattended scheduled path (cron fires, writes land, cost in budget) over a
    #   small fixed set. Turn OFF after the burn-in week.
    XE_ENGINE_BURNIN_NIGHTLY_ENABLED: bool = os.getenv("XE_ENGINE_BURNIN_NIGHTLY_ENABLED", "0").lower() in {"1", "true", "yes"}
    #   Which coverage tier the nightly burn-in runs over (small + fixed = the
    #   repetition leg; default active_coverage ~20 names ≈ $2/night).
    XE_ENGINE_BURNIN_TIER: str = os.getenv("XE_ENGINE_BURNIN_TIER", "active_coverage")
    # XE_REPRICE_ENABLED — the "form your own view" driver-override re-price bridge
    #   (driver_reprice.reprice_with_driver_adjustments + POST /engines/valuation/
    #   xe-reprice). Deterministic + LLM-free + read-only; ship-dark (default off →
    #   ship_dark passthrough) until the Phase-6 cutover, flipped together with the
    #   read-path repoint + NEXT_PUBLIC_XE_BRIEF.
    XE_REPRICE_ENABLED: bool = os.getenv("XE_REPRICE_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_BRIEF_TOOLS — server-side ship-dark gate for the engine chat-EDIT branch
    #   inside copilot_tools.whatif_valuation (the 5 explain_* interrogation tools
    #   are always registered — they no-op cleanly on non-engine rows — but the NL
    #   what-if REROUTE to the engine reprice bridge only fires when this is on).
    #   Unset → follows XE_REPRICE_ENABLED (so enabling the bridge in dev routes the
    #   chat-edit too). Flipped at the Phase-6 cutover with NEXT_PUBLIC_XE_BRIEF.
    XE_BRIEF_TOOLS: bool = os.getenv(
        "XE_BRIEF_TOOLS",
        os.getenv("XE_REPRICE_ENABLED", "0"),
    ).lower() in {"1", "true", "yes"}
    # ── Phase 5 — integrity guards as CI (ship-dark, default OFF) ────────────
    # XE_MONITORS_ENABLED: gates the nightly integrity-monitor cron
    #   (job_expectations_monitors: anchor alarm + entropy floor + coverage
    #   autopilot READ pass) AND the monitor-snapshot persistence. Read-only over
    #   the ledger/distributions — no engine output changes. The monitors are also
    #   runnable manually on the worker (scripts/run_expectations_monitors.py)
    #   regardless of this flag; it only gates the CRON + the snapshot writes.
    XE_MONITORS_ENABLED: bool = os.getenv("XE_MONITORS_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_COVERAGE_AUTOPILOT_ENABLED: the coverage autopilot's WRITE path — it
    #   mutates interval_calibration_maps.widen_mult toward the 75-85% realized
    #   P10-P90 coverage target. This CHANGES published interval widths, so it is
    #   a real engine effect gated SEPARATELY from the read-only monitors and
    #   default OFF. Needs resolved forecast_scores (nothing resolves at the 365d
    #   horizon during a 2-week burn-in) so it is a no-op until outcomes accrue.
    XE_COVERAGE_AUTOPILOT_ENABLED: bool = os.getenv("XE_COVERAGE_AUTOPILOT_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_PIT_ENGINE_ENABLED: gates the anchored blind-PIT ENGINE-mode persistence
    #   (pit_engine_runs). The harness itself runs read-only without the flag; the
    #   flag only gates writing the pit_engine_runs rows.
    XE_PIT_ENGINE_ENABLED: bool = os.getenv("XE_PIT_ENGINE_ENABLED", "0").lower() in {"1", "true", "yes"}
    # ── Factor-conditioner #1 — macro-regime countercyclical ERP (SHIP-DARK) ──
    # XE_REGIME_CONDITIONER_ENABLED: gates the deterministic, PIT-valid macro-
    #   regime temperature (expectations/regime_conditioner.py) that applies a
    #   COUNTERCYCLICAL additive ERP adjustment inside the prior assembler's
    #   WACC chain. Motivation (clean PIT grid, 2026-07-05): the deterministic
    #   spine is PROCYCLICALLY bullish (+54-72% implied at the 2021-11/2022-01
    #   pre-crash tops, realized −15..−25%) because every input is peak-cycle;
    #   a hot regime must RAISE the risk premium (damp fair value), a
    #   washed-out one may lower it slightly (the engine was RIGHT to be
    #   bullish at the 2023-01 bottom — do not kill that). Default OFF → ZERO
    #   behavior change, live and PIT. The factor spec (weights/normalizers)
    #   is FROZEN as module constants in regime_conditioner.py — deliberately
    #   NOT env-tunable, so the PIT A/B stays reproducible. Like the other XE
    #   gates, the runtime check reads the env at call time (this frozen
    #   Settings field documents the flag + default for prod).
    XE_REGIME_CONDITIONER_ENABLED: bool = os.getenv("XE_REGIME_CONDITIONER_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_REGIME_ERP_BPS_MAX: the ERP adjustment (in bps) applied at
    #   |temperature| = 1; the applied adjustment is bps_max × temperature
    #   (signed, ADDITIVE on top of whatever ERP the WACC chain resolves).
    XE_REGIME_ERP_BPS_MAX: int = int(os.getenv("XE_REGIME_ERP_BPS_MAX", "200"))
    # XE_SECTOR_CONDITIONER_ENABLED (Factor #2, 2026-07-05): gates the
    #   deterministic SECTOR-CYCLE conditioner (expectations/sector_conditioner
    #   .py) — a 3-layer regime stack (market [Factor #1] → sector [this] → name
    #   [the v3 name-scale]). It ADDS a sector-cyclical tilt in [-1, +1]
    #   (sector-ETF extension vs its own 3y trend + the current-regime sector
    #   forward-return base rate + a live industry_outlook overlay) to the macro
    #   damping temperature before the ERP mapping. Motivation (clean PIT grid):
    #   Factor #1 damps a cyclical top the same as a defensive name; XOM
    #   @2021-11 was OVER-DAMPED (implied +2%, realized +71%) because a
    #   washed-out sector (XLE far below trend) was invisible. A cheap sector
    #   UN-DAMPS (tilt<0 → less fair-value damping); a hot sector damps MORE.
    #   Composes on TOP of Factor #1 (a SECOND independent gate): OFF →
    #   combined_temp == the macro temperature → ZERO behavior change vs v3,
    #   byte-identical, live and PIT. When Factor #1 (XE_REGIME_CONDITIONER_
    #   ENABLED) is off, this whole block is a no-op regardless. The internal
    #   blend weights are FROZEN module constants (NOT env) so the forward-ledger
    #   A/B stays reproducible; the runtime gate reads env at call time.
    XE_SECTOR_CONDITIONER_ENABLED: bool = os.getenv("XE_SECTOR_CONDITIONER_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_SECTOR_TILT_WEIGHT: the outer weight on the sector tilt when composed
    #   onto the macro damping temperature — combined_temp =
    #   clamp(macro_temp + weight × sector_tilt, -1, 1). Default 0.5; clamped to
    #   [0, 1]. The ONLY sector knob besides the enable flag (internal
    #   ext/regime blend weights are frozen).
    XE_SECTOR_TILT_WEIGHT: float = float(os.getenv("XE_SECTOR_TILT_WEIGHT", "0.5"))
    # ── Phase 4 — narrator / scenarios / triggers / belief updates (all SHIP-DARK,
    #   default OFF; additive on top of the locked engine object). Each is an
    #   independent gate so burn-in (XE_ENGINE_ENABLED=1, the rest 0) is UNCHANGED
    #   in cost + behavior — none of these run during burn-in.
    # XE_NARRATOR_ENABLED (PR-4.1): ONE Sonnet call over the LOCKED distribution
    #   object → thesis + quantified variant perception + pre-mortem. A prose-number
    #   VALIDATOR drops any sentence whose number does not match the locked object;
    #   numbers NEVER regenerate from the LLM. No template auto-synthesis (a missing
    #   narrative yields a numbers-only brief, explicitly labeled). Adds ~1 LLM call
    #   per published symbol only when ON.
    XE_NARRATOR_ENABLED: bool = os.getenv("XE_NARRATOR_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_NARRATOR_MODEL: str = os.getenv("XE_NARRATOR_MODEL", "claude-sonnet-5")
    # XE_SCENARIOS_ENABLED (PR-4.2): cluster bear/base/bull from the posterior MC
    #   draws (quantile slices + dominant-driver attribution) and attach a
    #   falsifier trigger {metric, comparator, threshold, deadline} to each. Pure
    #   deterministic compute (re-runs the seeded MC on the aggregator's posterior
    #   prior — no LLM). Off during burn-in.
    XE_SCENARIOS_ENABLED: bool = os.getenv("XE_SCENARIOS_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_SCENARIO_TRIGGERS_ENABLED (PR-4.2): gates BOTH the scenario_triggers
    #   persistence AND the falsifier-watcher wired into job_event_driven_reanalysis
    #   (a fired trigger → a reanalysis candidate + fires any matching user
    #   examined_conviction revisit condition = the ACC bridge). Default OFF.
    XE_SCENARIO_TRIGGERS_ENABLED: bool = os.getenv("XE_SCENARIO_TRIGGERS_ENABLED", "0").lower() in {"1", "true", "yes"}
    # XE_BELIEF_UPDATE_ENABLED (PR-4.3): scoped belief updates — a small event →
    #   one bounded, logged delta (cheap, no full pipeline); an earnings print /
    #   fired trigger → a full run_symbol re-run. Default OFF.
    XE_BELIEF_UPDATE_ENABLED: bool = os.getenv("XE_BELIEF_UPDATE_ENABLED", "0").lower() in {"1", "true", "yes"}
    XE_BELIEF_UPDATE_MODEL: str = os.getenv("XE_BELIEF_UPDATE_MODEL", "claude-haiku-4-5-20251001")
    MACRO_OUTLOOK_BACKFILL_YEARS: int = int(os.getenv("MACRO_OUTLOOK_BACKFILL_YEARS", "5"))
    # Macro overlay — daily spot panel + WACC/scenario tilts + LA prompt block.
    MACRO_PANEL_REFRESH_ENABLED: bool = os.getenv("MACRO_PANEL_REFRESH_ENABLED", "true").lower() in {"1", "true", "yes"}
    MACRO_OVERLAY_ENABLED: bool = os.getenv("MACRO_OVERLAY_ENABLED", "true").lower() in {"1", "true", "yes"}
    GEOPOLITICS_ENABLED: bool = os.getenv("GEOPOLITICS_ENABLED", "true").lower() in {"1", "true", "yes"}
    GEOPOLITICS_MODEL: str = os.getenv("GEOPOLITICS_MODEL", "claude-haiku-4-5")
    # Top-down Phase 2 — industry outlook engine (Haiku-synthesized GICS industry views).
    INDUSTRY_OUTLOOK_ENABLED: bool = os.getenv("INDUSTRY_OUTLOOK_ENABLED", "false").lower() in {"1", "true", "yes"}
    INDUSTRY_OUTLOOK_HAIKU_MODEL: str = os.getenv("INDUSTRY_OUTLOOK_HAIKU_MODEL", "claude-haiku-4-5-20251001")
    INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD: float = float(os.getenv("INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD", "100.0"))
    INDUSTRY_OUTLOOK_MAX_INDUSTRIES: int = int(os.getenv("INDUSTRY_OUTLOOK_MAX_INDUSTRIES", "30"))
    INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED: bool = os.getenv("INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED", "true").lower() in {"1", "true", "yes"}
    # Top-down Phase 3 — calibrator industry-anchor wiring (default ON; graceful no-op without industry_outlook data).
    INDUSTRY_ANCHOR_ENABLED: bool = os.getenv("INDUSTRY_ANCHOR_ENABLED", "true").lower() in {"1", "true", "yes"}
    INDUSTRY_ANCHOR_FRESHNESS_DAYS: int = int(os.getenv("INDUSTRY_ANCHOR_FRESHNESS_DAYS", "120"))
    INDUSTRY_ANCHOR_MIN_CONFIDENCE: float = float(os.getenv("INDUSTRY_ANCHOR_MIN_CONFIDENCE", "0.4"))
    # Top-down Phase 4 — sector strategy engine (deterministic compositor + Haiku narrative).
    SECTOR_STRATEGY_ENABLED: bool = os.getenv("SECTOR_STRATEGY_ENABLED", "false").lower() in {"1", "true", "yes"}
    SECTOR_STRATEGY_HAIKU_MODEL: str = os.getenv("SECTOR_STRATEGY_HAIKU_MODEL", "claude-haiku-4-5-20251001")
    SECTOR_STRATEGY_QUARTERLY_BUDGET_USD: float = float(os.getenv("SECTOR_STRATEGY_QUARTERLY_BUDGET_USD", "30.0"))
    SECTOR_STRATEGY_HAIKU_CACHE_ENABLED: bool = os.getenv("SECTOR_STRATEGY_HAIKU_CACHE_ENABLED", "true").lower() in {"1", "true", "yes"}
    # Top-down Phase 5 — theme cascade engine (Sonnet-derived cross-sector themes + impact graph).
    THEME_CASCADE_ENABLED: bool = os.getenv("THEME_CASCADE_ENABLED", "false").lower() in {"1", "true", "yes"}
    THEME_CASCADE_MODEL: str = os.getenv("THEME_CASCADE_MODEL", "claude-sonnet-5")
    THEME_CASCADE_QUARTERLY_BUDGET_USD: float = float(os.getenv("THEME_CASCADE_QUARTERLY_BUDGET_USD", "60.0"))
    THEME_CASCADE_MAX_THEMES: int = int(os.getenv("THEME_CASCADE_MAX_THEMES", "15"))
    THEME_CASCADE_CACHE_ENABLED: bool = os.getenv("THEME_CASCADE_CACHE_ENABLED", "true").lower() in {"1", "true", "yes"}
    # Top-down Phase 6 — single env-var off-switch for the LA briefing macro+industry block.
    TOP_DOWN_BRIEFING_ENABLED: bool = os.getenv("TOP_DOWN_BRIEFING_ENABLED", "false").lower() in {"1", "true", "yes"}
    # News pipeline Phase A — raw news ingestion. Master switch + per-source kill switches.
    # Default OFF so production behavior is unchanged on merge; flip to true after verification.
    NEWS_INGESTION_ENABLED: bool = os.getenv("NEWS_INGESTION_ENABLED", "false").lower() in {"1", "true", "yes"}
    NEWS_INGESTION_YAHOO_ENABLED: bool = os.getenv("NEWS_INGESTION_YAHOO_ENABLED", "true").lower() in {"1", "true", "yes"}
    NEWS_INGESTION_GDELT_ENABLED: bool = os.getenv("NEWS_INGESTION_GDELT_ENABLED", "true").lower() in {"1", "true", "yes"}
    NEWS_INGESTION_PRWIRE_ENABLED: bool = os.getenv("NEWS_INGESTION_PRWIRE_ENABLED", "true").lower() in {"1", "true", "yes"}
    NEWS_INGESTION_POLYGON_ENABLED: bool = os.getenv("NEWS_INGESTION_POLYGON_ENABLED", "true").lower() in {"1", "true", "yes"}
    # B1.b — specialist trade-pub RSS (Endpoints, Stat News, Fierce Biotech,
    # Modern Healthcare, Politico Pro, Reuters Agency). Higher signal density
    # than the GDELT firehose for sector-specific catalysts. Default on; the
    # parent NEWS_INGESTION_ENABLED still gates the whole subsystem.
    NEWS_INGESTION_SPECIALIST_ENABLED: bool = os.getenv("NEWS_INGESTION_SPECIALIST_ENABLED", "true").lower() in {"1", "true", "yes"}
    NEWS_INGESTION_RETENTION_DAYS: int = int(os.getenv("NEWS_INGESTION_RETENTION_DAYS", "30"))
    # News pipeline Phase B — Haiku-based relevance classifier + symbol fanout.
    # Reads pending rows from news_articles_raw, classifies materiality, fans
    # out to direct/adjacent/sector_wide symbols, persists to news_events +
    # news_event_symbol_link. Default OFF until verified.
    NEWS_CLASSIFIER_ENABLED: bool = os.getenv("NEWS_CLASSIFIER_ENABLED", "false").lower() in {"1", "true", "yes"}
    NEWS_CLASSIFIER_HAIKU_MODEL: str = os.getenv("NEWS_CLASSIFIER_HAIKU_MODEL", "claude-haiku-4-5-20251001")
    NEWS_CLASSIFIER_SEVERITY_FLOOR: str = os.getenv("NEWS_CLASSIFIER_SEVERITY_FLOOR", "medium")
    NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD: float = float(os.getenv("NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD", "300.0"))
    NEWS_CLASSIFIER_BATCH_SIZE: int = int(os.getenv("NEWS_CLASSIFIER_BATCH_SIZE", "50"))
    NEWS_CLASSIFIER_THEME_BOOST_ENABLED: bool = os.getenv("NEWS_CLASSIFIER_THEME_BOOST_ENABLED", "true").lower() in {"1", "true", "yes"}
    NEWS_CLASSIFIER_FANOUT_SECTOR_WIDE_CAP: int = int(os.getenv("NEWS_CLASSIFIER_FANOUT_SECTOR_WIDE_CAP", "50"))
    # News pipeline Phase C — wires news_events + news_event_symbol_link into
    # reanalysis_triggers as the 6th trigger type. Separate kill switch from
    # the master TRIGGER_REANALYSIS_ENABLED so operators can disable just the
    # news-driven trigger without affecting the existing 5. Default OFF.
    TRIGGER_NEWS_EVENTS_ENABLED: bool = os.getenv("TRIGGER_NEWS_EVENTS_ENABLED", "false").lower() in {"1", "true", "yes"}
    # News pipeline Phase D — surfaces a "RECENT MATERIAL EVENTS" subsection
    # inside the top-down briefing block that the Lead Analyst reads. Separate
    # kill switch from Phase C so operators can enable in-context awareness
    # independently of the refresh trigger. Default OFF.
    NEWS_MONITOR_BRIEFING_ENABLED: bool = os.getenv("NEWS_MONITOR_BRIEFING_ENABLED", "false").lower() in {"1", "true", "yes"}
    NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS: int = int(os.getenv("NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS", "72"))
    NEWS_MONITOR_BRIEFING_MAX_EVENTS: int = int(os.getenv("NEWS_MONITOR_BRIEFING_MAX_EVENTS", "5"))

    # Reanalysis manual gate (2026-05-24) — when ON (default), the
    # event-driven reanalysis + net-new-eligible crons ENQUEUE triggered
    # symbols to reanalysis_queue for human approval on the founder dashboard
    # instead of auto-running the Lead Analyst (Opus is ~$4-5/symbol; an
    # unattended backlog produced large spend). Set to "0" to restore the
    # legacy auto-run behavior.
    REANALYSIS_MANUAL_GATE: bool = os.getenv("REANALYSIS_MANUAL_GATE", "true").lower() in {"1", "true", "yes"}

    # IPO Research feature
    IPO_ENGINE_ENABLED: bool = os.getenv("IPO_ENGINE_ENABLED", "true").lower() in {"1", "true", "yes"}
    IPO_ANALYST_ENABLED: bool = os.getenv("IPO_ANALYST_ENABLED", "true").lower() in {"1", "true", "yes"}
    IPO_ANALYST_MODEL: str = os.getenv("IPO_ANALYST_MODEL", "claude-sonnet-5")
    IPO_CALENDAR_SOURCE: str = os.getenv("IPO_CALENDAR_SOURCE", "fmp")
    IPO_TRACKING_WINDOW_DAYS: int = int(os.getenv("IPO_TRACKING_WINDOW_DAYS", "90"))
    # Sonnet, not Haiku: the S-1 extraction is a complex multi-field structured
    # output (nested financials + cap-table objects). Haiku returned empty/partial
    # results even with a schema (same weakness documented for the Assumptions
    # Researcher); Sonnet reliably fills the cap table (validated on SPCX).
    IPO_S1_EXTRACTION_MODEL: str = os.getenv("IPO_S1_EXTRACTION_MODEL", "claude-sonnet-5")
    IPO_ANALYST_MAX_ITERATIONS: int = int(os.getenv("IPO_ANALYST_MAX_ITERATIONS", "12"))
    S1_SCAN_LOOKBACK_DAYS: int = int(os.getenv("S1_SCAN_LOOKBACK_DAYS", "30"))

    # Engine defaults
    EMBED_MODEL: str = os.getenv("EMBED_MODEL", "text-embedding-3-small")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "claude-opus-5")
    ANALYST_MODEL: str = os.getenv("ANALYST_MODEL", "claude-opus-5")
    # Fallback OpenAI model used when ANALYST_MODEL/ADVISOR_MODEL is Claude but ANTHROPIC_API_KEY is absent
    OPENAI_FALLBACK_MODEL: str = os.getenv("OPENAI_FALLBACK_MODEL", "gpt-5.2")

    # Scheduler
    ENABLE_SCHEDULER: bool = os.getenv("ENABLE_SCHEDULER", "false").lower() in {"1", "true", "yes"}
    SCHEDULE_TZ: str = os.getenv("SCHEDULE_TZ", "UTC")
    DOCS_INGESTION_ENABLED_DEFAULT: bool = os.getenv("DOCS_INGESTION_ENABLED_DEFAULT", "true").lower() in {"1", "true", "yes"}

    # Auth
    ENABLE_AUTH: bool = os.getenv("ENABLE_AUTH", "false").lower() in {"1", "true", "yes"}
    SERVICE_API_KEY: str = os.getenv("SERVICE_API_KEY", "")
    # Per-user API keys (MCP / CLI — a Pro perk; tool exec stays Pro-gated)
    USER_API_KEYS_ENABLED: bool = os.getenv("USER_API_KEYS_ENABLED", "1").lower() in {"1", "true", "yes"}
    API_KEY_PREFIX: str = os.getenv("API_KEY_PREFIX", "dwo_")
    DEFAULT_USER_ID: str = os.getenv("DEFAULT_USER_ID", "default")
    REQUIRE_USER_LOGIN: bool = os.getenv(
        "REQUIRE_USER_LOGIN",
        "true" if os.getenv("SUPABASE_URL") else "false",
    ).lower() in {"1", "true", "yes"}
    ALLOW_INSECURE_USER_ID_HEADER: bool = os.getenv("ALLOW_INSECURE_USER_ID_HEADER", "false").lower() in {"1", "true", "yes"}
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_JWT_AUD: str = os.getenv("SUPABASE_JWT_AUD", "authenticated")
    SUPABASE_JWT_SECRET: str = os.getenv("SUPABASE_JWT_SECRET", "")
    ALLOW_INTERNAL_JOB_BYPASS: bool = os.getenv("ALLOW_INTERNAL_JOB_BYPASS", "false").lower() in {"1", "true", "yes"}
    INTERNAL_JOB_TOKEN: str = os.getenv("INTERNAL_JOB_TOKEN", "")

    # Advisor
    ADVISOR_USE_LLM: bool = os.getenv("ADVISOR_USE_LLM", "false").lower() in {"1", "true", "yes"}
    ADVISOR_MODEL: str = os.getenv("ADVISOR_MODEL", "claude-sonnet-5")

    # Broker integrations
    PLAID_CLIENT_ID: str = os.getenv("PLAID_CLIENT_ID", "")
    PLAID_SECRET: str = os.getenv("PLAID_SECRET", "")
    PLAID_ENV: str = os.getenv("PLAID_ENV", "sandbox")  # "sandbox" | "production"
    PLAID_ENABLED: bool = os.getenv("PLAID_ENABLED", "false").lower() in {"1", "true", "yes"}

    SCHWAB_CLIENT_ID: str = os.getenv("SCHWAB_CLIENT_ID", "")
    SCHWAB_CLIENT_SECRET: str = os.getenv("SCHWAB_CLIENT_SECRET", "")
    SCHWAB_REDIRECT_URI: str = os.getenv("SCHWAB_REDIRECT_URI", "")
    SCHWAB_ENABLED: bool = os.getenv("SCHWAB_ENABLED", "false").lower() in {"1", "true", "yes"}

    SNAPTRADE_CLIENT_ID: str = os.getenv("SNAPTRADE_CLIENT_ID", "")
    SNAPTRADE_CONSUMER_KEY: str = os.getenv("SNAPTRADE_CONSUMER_KEY", "")
    SNAPTRADE_REDIRECT_URI: str = os.getenv("SNAPTRADE_REDIRECT_URI", "")
    SNAPTRADE_ENABLED: bool = os.getenv("SNAPTRADE_ENABLED", "false").lower() in {"1", "true", "yes"}

    BROKER_ENCRYPTION_KEY: str = os.getenv("BROKER_ENCRYPTION_KEY", "")

    # IBKR (note: Fly cannot reach your local TWS/Gateway unless you tunnel/VPN)
    IBKR_HOST: str = os.getenv("IBKR_HOST", "127.0.0.1")
    IBKR_PORT: int = int(os.getenv("IBKR_PORT", "7497"))
    IBKR_CLIENT_ID: int = int(os.getenv("IBKR_CLIENT_ID", "7"))
    IBKR_FLEX_TOKEN: str = os.getenv("IBKR_FLEX_TOKEN", "")
    IBKR_FLEX_QUERY_ID: str = os.getenv("IBKR_FLEX_QUERY_ID", "")
    DEFAULT_ACCOUNT_ID: str = os.getenv("DEFAULT_ACCOUNT_ID", "primary")
    IBKR_ENABLED: bool = os.getenv("IBKR_ENABLED", "false").lower() in {"1", "true", "yes"}
    IBKR_MARKET_DATA_READ_ONLY_ENABLED: bool = os.getenv(
        "IBKR_MARKET_DATA_READ_ONLY_ENABLED", "false"
    ).lower() in {"1", "true", "yes"}
    IBKR_CONTRACT_DISCOVERY_ENABLED: bool = os.getenv(
        "IBKR_CONTRACT_DISCOVERY_ENABLED", "false"
    ).lower() in {"1", "true", "yes"}
    IBKR_CONTRACT_DISCOVERY_CLIENT_ID: int = int(os.getenv(
        "IBKR_CONTRACT_DISCOVERY_CLIENT_ID", "71"
    ))
    IBKR_MARKET_DATA_CLIENT_ID: int = int(os.getenv(
        "IBKR_MARKET_DATA_CLIENT_ID", "72"
    ))
    IBKR_TWS_READ_ONLY_ATTESTATION: str = os.getenv(
        "IBKR_TWS_READ_ONLY_ATTESTATION", ""
    )
    IBKR_MARKET_DATA_READ_ONLY_ATTESTATION: str = os.getenv(
        "IBKR_MARKET_DATA_READ_ONLY_ATTESTATION", ""
    )

    # Multi-account limits
    STARTER_MAX_ACCOUNTS: int = int(os.getenv("STARTER_MAX_ACCOUNTS", "1"))

    # Consensus engine (Phase 1A)
    CONSENSUS_ENABLED: bool = os.getenv("CONSENSUS_ENABLED", "1").lower() in {"1", "true", "yes"}
    CONSENSUS_TOP_N: int = int(os.getenv("CONSENSUS_TOP_N", "100"))

    # Comps engine (Phase 2B)
    COMPS_ENABLED: bool = os.getenv("COMPS_ENABLED", "1").lower() in {"1", "true", "yes"}
    COMPS_MAX_PEERS: int = int(os.getenv("COMPS_MAX_PEERS", "12"))
    COMPS_MIN_PEERS: int = int(os.getenv("COMPS_MIN_PEERS", "4"))

    # 13F institutional ownership engine (SEC EDGAR, free)
    INSTITUTIONAL_ENGINE_ENABLED: bool = os.getenv("INSTITUTIONAL_ENGINE_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Options flow signal (Polygon)
    ANALYST_OPTIONS_FLOW_ENABLED: bool = os.getenv("ANALYST_OPTIONS_FLOW_ENABLED", "1").lower() in {"1", "true", "yes"}
    OPTIONS_FLOW_SENTIMENT_ENABLED: bool = os.getenv("OPTIONS_FLOW_SENTIMENT_ENABLED", "1").lower() in {"1", "true", "yes"}

    # News sentiment signal (Polygon)
    ANALYST_NEWS_SENTIMENT_ENABLED: bool = os.getenv("ANALYST_NEWS_SENTIMENT_ENABLED", "1").lower() in {"1", "true", "yes"}

    # User screener rankings (personalized symbol shortlist)
    USER_RANKINGS_ENABLED: bool = os.getenv("USER_RANKINGS_ENABLED", "1").lower() in {"1", "true", "yes"}
    USER_RANKINGS_TOP_N: int = int(os.getenv("USER_RANKINGS_TOP_N", "200"))

    # Short book (Phase 7C)
    SHORT_BOOK_ENABLED: bool = os.getenv("SHORT_BOOK_ENABLED", "1").lower() in {"1", "true", "yes"}
    SHORT_BOOK_TOP_N: int = int(os.getenv("SHORT_BOOK_TOP_N", "10"))
    SHORT_BOOK_RISK_BUDGET_PCT: float = float(os.getenv("SHORT_BOOK_RISK_BUDGET_PCT", "0.20"))
    SHORT_MIN_MARKET_CAP: float = float(os.getenv("SHORT_MIN_MARKET_CAP", "500000000"))
    ANALYST_SHORT_ENABLED: bool = os.getenv("ANALYST_SHORT_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Factor exposure engine (Phase 6A)
    FACTOR_EXPOSURE_ENABLED: bool = os.getenv("FACTOR_EXPOSURE_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Earnings engine (Phase 4A)
    EARNINGS_ENGINE_ENABLED: bool = os.getenv("EARNINGS_ENGINE_ENABLED", "1").lower() in {"1", "true", "yes"}
    EARNINGS_PREVIEW_DAYS_AHEAD: int = int(os.getenv("EARNINGS_PREVIEW_DAYS_AHEAD", "3"))

    # Catalyst engine (Phase 5A)
    CATALYST_ENGINE_ENABLED: bool = os.getenv("CATALYST_ENGINE_ENABLED", "1").lower() in {"1", "true", "yes"}
    CATALYST_EXTRACTION_MAX_CHARS: int = int(os.getenv("CATALYST_EXTRACTION_MAX_CHARS", "15000"))

    # Workspace — portfolio analysis operating system
    FINDING_EXTRACTION_ENABLED: bool = os.getenv("FINDING_EXTRACTION_ENABLED", "0").lower() in {"1", "true", "yes"}
    WORKSPACE_FINDINGS_IN_CONTEXT: bool = os.getenv("WORKSPACE_FINDINGS_IN_CONTEXT", "0").lower() in {"1", "true", "yes"}

    # Web search (Claude native server-side tool)
    WEB_SEARCH_ENABLED: bool = os.getenv("WEB_SEARCH_ENABLED", "0").lower() in {"1", "true", "yes"}
    WEB_SEARCH_MAX_USES: int = int(os.getenv("WEB_SEARCH_MAX_USES", "3"))

    # Risk budget engine (Phase 6B)
    RISK_BUDGET_ENABLED: bool = os.getenv("RISK_BUDGET_ENABLED", "1").lower() in {"1", "true", "yes"}
    RISK_BUDGET_MIN_PCT: float = float(os.getenv("RISK_BUDGET_MIN_PCT", "0.02"))
    RISK_BUDGET_SOFT_CAP: float = float(os.getenv("RISK_BUDGET_SOFT_CAP", "0.12"))
    RISK_BUDGET_HARD_CAP: float = float(os.getenv("RISK_BUDGET_HARD_CAP", "0.20"))
    RISK_BUDGET_TOTAL: float = float(os.getenv("RISK_BUDGET_TOTAL", "0.15"))

    # Performance attribution (Phase 6C)
    ATTRIBUTION_ENABLED: bool = os.getenv("ATTRIBUTION_ENABLED", "1").lower() in {"1", "true", "yes"}
    ATTRIBUTION_PERIOD_DAYS: int = int(os.getenv("ATTRIBUTION_PERIOD_DAYS", "365"))

    # Debate agent (Phase 7A)
    ANALYST_USE_DEBATE: bool = os.getenv("ANALYST_USE_DEBATE", "1").lower() in {"1", "true", "yes"}
    DEBATE_ACTIVE_COVERAGE_ONLY: bool = os.getenv("DEBATE_ACTIVE_COVERAGE_ONLY", "1").lower() in {"1", "true", "yes"}
    DEBATE_MODEL: str = os.getenv("DEBATE_MODEL", "")

    # Company knowledge base (Phase 7B)
    KNOWLEDGE_BASE_ENABLED: bool = os.getenv("KNOWLEDGE_BASE_ENABLED", "1").lower() in {"1", "true", "yes"}
    KNOWLEDGE_BASE_MAX_ENTRIES_PER_TYPE: int = int(os.getenv("KNOWLEDGE_BASE_MAX_ENTRIES_PER_TYPE", "5"))
    KNOWLEDGE_BASE_LLM_UPDATES: bool = os.getenv("KNOWLEDGE_BASE_LLM_UPDATES", "1").lower() in {"1", "true", "yes"}

    # Portfolio intelligence (Phase 6D)
    PORTFOLIO_AWARE_ANALYST_ENABLED: bool = os.getenv("PORTFOLIO_AWARE_ANALYST_ENABLED", "1").lower() in {"1", "true", "yes"}
    REBALANCE_MIN_DELTA_PCT: float = float(os.getenv("REBALANCE_MIN_DELTA_PCT", "0.01"))
    REBALANCE_AUTO_PROMOTE_PCT: float = float(os.getenv("REBALANCE_AUTO_PROMOTE_PCT", "0.02"))

    # Portfolio review
    PORTFOLIO_REVIEW_ENABLED: bool = os.getenv("PORTFOLIO_REVIEW_ENABLED", "1").lower() in {"1", "true", "yes"}
    NEW_MONEY_ALLOCATOR_ENABLED: bool = os.getenv("NEW_MONEY_ALLOCATOR_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Event monitor (Phase 5B)
    EVENT_MONITOR_ENABLED: bool = os.getenv("EVENT_MONITOR_ENABLED", "0").lower() in {"1", "true", "yes"}
    EVENT_MONITOR_INTERVAL_MINUTES: int = int(os.getenv("EVENT_MONITOR_INTERVAL_MINUTES", "15"))
    PRICE_MOVE_THRESHOLD_PCT: float = float(os.getenv("PRICE_MOVE_THRESHOLD_PCT", "0.05"))

    # Billing & subscriptions (Stripe)
    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    STRIPE_INVESTOR_PRICE_ID: str = os.getenv("STRIPE_INVESTOR_PRICE_ID", "")  # legacy compat
    STRIPE_PRO_PRICE_ID: str = os.getenv("STRIPE_PRO_PRICE_ID", os.getenv("STRIPE_INVESTOR_PRICE_ID", ""))
    STRIPE_PRO_ANNUAL_PRICE_ID: str = os.getenv("STRIPE_PRO_ANNUAL_PRICE_ID", "")
    STRIPE_ADVISOR_PRICE_ID: str = os.getenv("STRIPE_ADVISOR_PRICE_ID", "")
    STRIPE_ADVISOR_ANNUAL_PRICE_ID: str = os.getenv("STRIPE_ADVISOR_ANNUAL_PRICE_ID", "")
    BILLING_ENABLED: bool = os.getenv("BILLING_ENABLED", "1").lower() in {"1", "true", "yes"}
    TRIAL_DAYS_INVESTOR: int = int(os.getenv("TRIAL_DAYS_INVESTOR", "14"))  # legacy name
    TRIAL_DAYS_PRO: int = int(os.getenv("TRIAL_DAYS_PRO", os.getenv("TRIAL_DAYS_INVESTOR", "14")))
    PLAN_GATING_ENABLED: bool = os.getenv("PLAN_GATING_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Pay-per-use wallet (Phase 7.45). Kill switch: set to 0 to skip all debit
    # enforcement — analyses run free (infra still writes ledger entries at 0).
    WALLET_ENFORCEMENT_ENABLED: bool = os.getenv("WALLET_ENFORCEMENT_ENABLED", "1").lower() in {"1", "true", "yes"}
    # $ per on-demand analysis (exposed for future tuning; debit logic in wallet.py).
    WALLET_ANALYSIS_COST_CENTS: int = int(os.getenv("WALLET_ANALYSIS_COST_CENTS", "500"))
    # Pro monthly included analyses.
    # Phase 7.49-followup — bumped 10 → 20 so Pro doesn't feel restrictive.
    # See `WALLET_PRO_FREE_RUNS` env var on Fly which overrides this default
    # for prod. Subscribers get the new cap on next monthly invoice.paid.
    WALLET_PRO_FREE_RUNS: int = int(os.getenv("WALLET_PRO_FREE_RUNS", "20"))

    # Starter tier usage limits
    STARTER_CHAT_LIMIT_PER_DAY: int = int(os.getenv("STARTER_CHAT_LIMIT_PER_DAY", "3"))
    STARTER_RESEARCH_LIMIT_PER_DAY: int = int(os.getenv("STARTER_RESEARCH_LIMIT_PER_DAY", "1"))
    STARTER_SCREENER_VISIBLE: int = int(os.getenv("STARTER_SCREENER_VISIBLE", "25"))
    STARTER_IDEAS_VISIBLE: int = int(os.getenv("STARTER_IDEAS_VISIBLE", "3"))
    STARTER_INSIGHTS_VISIBLE: int = int(os.getenv("STARTER_INSIGHTS_VISIBLE", "1"))
    STARTER_MAX_GOALS: int = int(os.getenv("STARTER_MAX_GOALS", "2"))
    STARTER_MAX_BROKER_CONNECTIONS: int = int(os.getenv("STARTER_MAX_BROKER_CONNECTIONS", "1"))

    # Account management
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    ACCOUNT_DELETION_ENABLED: bool = os.getenv("ACCOUNT_DELETION_ENABLED", "true").lower() in {"1", "true", "yes"}

    # Demo mode
    DEMO_MODE_ENABLED: bool = os.getenv("DEMO_MODE_ENABLED", "0").lower() in {"1", "true", "yes"}

    # Screenshot portfolio extraction
    SCREENSHOT_EXTRACT_ENABLED: bool = os.getenv("SCREENSHOT_EXTRACT_ENABLED", "1").lower() in {"1", "true", "yes"}
    SCREENSHOT_EXTRACT_MODEL: str = os.getenv("SCREENSHOT_EXTRACT_MODEL", "claude-haiku-4-5")

    # Sentry error monitoring
    SENTRY_DSN: str = os.getenv("SENTRY_DSN", "")
    SENTRY_TRACES_SAMPLE_RATE: float = float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1"))

    # Feedback / Resend email
    RESEND_API_KEY: str = os.getenv("RESEND_API_KEY", "")
    FEEDBACK_TO_EMAIL: str = os.getenv("FEEDBACK_TO_EMAIL", "contact@example.com")
    # Must be an address Resend will send as (verified domain, or the sandbox
    # contact@example.com). The old "contact@example.com" default was neither,
    # so contact-form sends were rejected and silently downgraded to log-only.
    FEEDBACK_FROM_EMAIL: str = os.getenv(
        "FEEDBACK_FROM_EMAIL",
        os.getenv("EMAIL_FROM_ADDRESS", "Dawo <contact@example.com>"),
    )
    EMAIL_FROM_ADDRESS: str = os.getenv("EMAIL_FROM_ADDRESS", "Dawo <contact@example.com>")
    EMAIL_ENABLED: bool = os.getenv("EMAIL_ENABLED", "1").lower() in ("1", "true", "yes")
    INTEGRITY_OPERATOR_USER_ID: str = os.getenv("INTEGRITY_OPERATOR_USER_ID", "")
    INTEGRITY_OPERATOR_EMAIL: str = os.getenv("INTEGRITY_OPERATOR_EMAIL", os.getenv("FEEDBACK_TO_EMAIL", "contact@example.com"))
    INTEGRITY_OPERATOR_EMAIL_ENABLED: bool = os.getenv("INTEGRITY_OPERATOR_EMAIL_ENABLED", "1").lower() in ("1", "true", "yes")
    ANALYSIS_QUALITY_BASELINE_ENABLED: bool = os.getenv("ANALYSIS_QUALITY_BASELINE_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYSIS_QUALITY_BASELINE_SCOPE: str = os.getenv("ANALYSIS_QUALITY_BASELINE_SCOPE", "demo_portfolio")
    ANALYSIS_QUALITY_BASELINE_SYMBOLS: str = os.getenv(
        "ANALYSIS_QUALITY_BASELINE_SYMBOLS",
        "AAPL,MSFT,NVDA,GOOGL,META,AMZN,AVGO,UBER",
    )
    ANALYSIS_QUALITY_BASELINE_INCLUDE_TSM: bool = os.getenv("ANALYSIS_QUALITY_BASELINE_INCLUDE_TSM", "0").lower() in {"1", "true", "yes"}
    ANALYSIS_FORECAST_RESOLUTION_ENABLED: bool = os.getenv("ANALYSIS_FORECAST_RESOLUTION_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYSIS_FORECAST_RESOLUTION_MAX_SYMBOLS: int = int(os.getenv("ANALYSIS_FORECAST_RESOLUTION_MAX_SYMBOLS", "250"))
    ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE: int = int(os.getenv("ANALYSIS_FORECAST_ACCURACY_MIN_SAMPLE", "5"))
    ANALYSIS_REPLAY_BACKFILL_ENABLED: bool = os.getenv("ANALYSIS_REPLAY_BACKFILL_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYSIS_REPLAY_BACKFILL_MAX_ROWS: int = int(os.getenv("ANALYSIS_REPLAY_BACKFILL_MAX_ROWS", "5000"))
    ANALYSIS_REPLAY_BACKFILL_MIN_PRIOR: int = int(os.getenv("ANALYSIS_REPLAY_BACKFILL_MIN_PRIOR", "4"))

    # Coverage slots: total symbols analyzed per user (holdings + opportunities)
    COVERAGE_CAP_STARTER: int = int(os.getenv("COVERAGE_CAP_STARTER", "30"))
    COVERAGE_CAP_PRO: int = int(os.getenv("COVERAGE_CAP_PRO", "75"))
    COVERAGE_CAP_ADVISOR: int = int(os.getenv("COVERAGE_CAP_ADVISOR", "200"))
    ADVISOR_MAX_BROKER_CONNECTIONS: int = int(os.getenv("ADVISOR_MAX_BROKER_CONNECTIONS", "10"))
    ADVISOR_MAX_CLIENT_PORTFOLIOS: int = int(os.getenv("ADVISOR_MAX_CLIENT_PORTFOLIOS", "25"))
    ADVISOR_MAX_SEATS: int = int(os.getenv("ADVISOR_MAX_SEATS", "3"))
    PRO_MAX_BROKER_CONNECTIONS: int = int(os.getenv("PRO_MAX_BROKER_CONNECTIONS", "3"))

    # Analyst quality improvements (conviction calibration)
    ANALYST_FORENSIC_CAP_ENABLED: bool = os.getenv("ANALYST_FORENSIC_CAP_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_SECTOR_MOMENTUM_PENALTY_ENABLED: bool = os.getenv("ANALYST_SECTOR_MOMENTUM_PENALTY_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_CONSENSUS_DISAGREEMENT_ENABLED: bool = os.getenv("ANALYST_CONSENSUS_DISAGREEMENT_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Advisor enhancements
    ADVISOR_STREAMING_ENABLED: bool = os.getenv("ADVISOR_STREAMING_ENABLED", "1").lower() in {"1", "true", "yes"}
    ADVISOR_PORTFOLIO_CONTEXT_ENABLED: bool = os.getenv("ADVISOR_PORTFOLIO_CONTEXT_ENABLED", "1").lower() in {"1", "true", "yes"}
    ADVISOR_PROACTIVE_INSIGHTS_ENABLED: bool = os.getenv("ADVISOR_PROACTIVE_INSIGHTS_ENABLED", "1").lower() in {"1", "true", "yes"}

    # News params
    NEWS_LOOKBACK_DAYS: int = int(os.getenv("NEWS_LOOKBACK_DAYS", "30"))
    NEWS_LIMIT: int = int(os.getenv("NEWS_LIMIT", "10"))

    # Doc loader size caps
    MAX_PROFILE_CHARS: int = int(os.getenv("MAX_PROFILE_CHARS", "35000"))
    MAX_FIN_CHARS: int = int(os.getenv("MAX_FIN_CHARS", "35000"))

    # International holdings (price-only for UK, EU, JP, HK, SG exchanges)
    INTL_HOLDINGS_ENABLED: bool = os.getenv("INTL_HOLDINGS_ENABLED", "0").lower() in {"1", "true", "yes"}

    # Universe table config
    UNIVERSE_US_TABLE: str = os.getenv("UNIVERSE_US_TABLE", "universe_us")
    UNIVERSE_INDIA_TABLE: str = os.getenv("UNIVERSE_INDIA_TABLE", "universe_india")
    UNIVERSE_SYMBOL_COL: str = os.getenv("UNIVERSE_SYMBOL_COL", "symbol")

    # Analyst pipeline feature flags (mirrors os.getenv in analyst.py)
    ANALYST_FACTS_ENABLED: bool = os.getenv("ANALYST_FACTS_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_CONSENSUS_ENABLED: bool = os.getenv("ANALYST_CONSENSUS_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_FORENSIC_ENABLED: bool = os.getenv("ANALYST_FORENSIC_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_COMPS_ENABLED: bool = os.getenv("ANALYST_COMPS_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_USE_FORWARD_MODEL: bool = os.getenv("ANALYST_USE_FORWARD_MODEL", "1").lower() in {"1", "true", "yes"}
    ANALYST_THESIS_ENABLED: bool = os.getenv("ANALYST_THESIS_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_FILING_SENTIMENT_ENABLED: bool = os.getenv("ANALYST_FILING_SENTIMENT_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_CATALYST_ENABLED: bool = os.getenv("ANALYST_CATALYST_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_KNOWLEDGE_BASE_ENABLED: bool = os.getenv("ANALYST_KNOWLEDGE_BASE_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_INSIDER_ENABLED: bool = os.getenv("ANALYST_INSIDER_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_TARGET_RANGE_ENABLED: bool = os.getenv("ANALYST_TARGET_RANGE_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_CONVICTION_V2_ENABLED: bool = os.getenv("ANALYST_CONVICTION_V2_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_BALANCE_SHEET_V2_ENABLED: bool = os.getenv("ANALYST_BALANCE_SHEET_V2_ENABLED", "1").lower() in {"1", "true", "yes"}
    ANALYST_EARNINGS_CONTEXT_ENABLED: bool = os.getenv("ANALYST_EARNINGS_CONTEXT_ENABLED", "1").lower() in {"1", "true", "yes"}

    # Authored-Conviction Coverage (ACC Phase 0) — the user-authored conviction
    # artifact write-path + the nightly ACC rollup.
    EXAMINED_CONVICTION_ENABLED: bool = os.getenv("EXAMINED_CONVICTION_ENABLED", "1").lower() in {"1", "true", "yes"}
    ACC_WINDOW_DAYS: int = int(os.getenv("ACC_WINDOW_DAYS", "90"))
    ACC_SNAPSHOT_ENABLED: bool = os.getenv("ACC_SNAPSHOT_ENABLED", "1").lower() in {"1", "true", "yes"}   # gate the scheduler job

    # Holistic-agentic build (2026-06-29) — gate the nightly Portfolio Review Agent
    # job + the weekly Top-Down (market read) job. Default OFF (ship-dark); the
    # agents themselves also self-gate on their own *_AGENT_ENABLED flags.
    PORTFOLIO_REVIEW_JOB_ENABLED: bool = os.getenv("PORTFOLIO_REVIEW_JOB_ENABLED", "0").lower() in {"1", "true", "yes"}
    MARKET_READ_JOB_ENABLED: bool = os.getenv("MARKET_READ_JOB_ENABLED", "0").lower() in {"1", "true", "yes"}
    PORTFOLIO_REVIEW_MAX_PER_RUN: int = int(os.getenv("PORTFOLIO_REVIEW_MAX_PER_RUN", "100"))

    # Lead Analyst freshness window (Phase Q5, 2026-05-12) — single source
    # of truth for "how stale before we hide / retrigger". Pre-Q5 the
    # symbol-detail read (`analyst.get_research`) defaulted to 7 days
    # while the Opportunities surface (`opportunities._load_deep_pool`)
    # defaulted to 30 days from the same env var, producing the
    # cutoff-mismatch bug where symbols surfaced on Opportunities but
    # rendered "Limited coverage" on the detail page because their LA
    # row was 8-30 days old. Both callers now read this constant.
    LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS: int = int(
        os.getenv("LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", "30")
    )

    # Phase A cost-optimization (2026-05-21) — when the LA's
    # finalize_report reconciler rejects a submission, route the FIRST
    # repair attempt to a cheaper model rather than burning a full Opus
    # retry. Reconciler errors are structured schema/format violations
    # (narrative_drivers schema, consensus citation drift, per-scenario
    # price mismatch) — well-defined work that a smaller model can fix
    # without compromising the underlying analysis. Empty string disables
    # the repair path (legacy behavior: all retries go back through Opus).
    # Default 'claude-sonnet-4-6' enables ~$0.12/symbol savings
    # on the ~30% of symbols that hit the reconciler retry path today.
    LA_FINALIZE_REPAIR_MODEL: str = os.getenv(
        "LA_FINALIZE_REPAIR_MODEL", "claude-sonnet-5"
    )

    # Phase B cost-optimization (2026-05-21) — pre-compute the
    # adversarial_challenge + bull_champion Haiku briefs ONCE before the
    # LA loop kicks off and splice them into the initial briefing. The
    # LA can then satisfy the reconciler's symmetric-coverage gate by
    # echoing >=2 bear_cases + >=2 bull_cases inline on finalize_report
    # (already an accepted reconciler path) instead of round-tripping
    # the Haiku calls mid-loop. Eliminates 2 Opus iterations per symbol
    # whose only job was to invoke the bear/bull tools and shuffle their
    # 1.5K-token responses through the conversation tail.
    # Default OFF until smoke-validated; set to '1' to enable.
    LA_PRECOMPUTE_BEAR_BULL: bool = os.getenv(
        "LA_PRECOMPUTE_BEAR_BULL", "0"
    ).lower() in ("1", "true", "yes")

    # Phase C cost-optimization (2026-05-21) — conversation tail
    # compression. By LA turn 8-10 the `messages` array carries ~10K
    # tokens of past tool_results being re-sent uncached every turn at
    # $15/MTOK input ($1.50 per symbol just on re-reading). This setting
    # truncates older tool_result JSON to keep the conversation
    # manageable while preserving the most-recent `keep_recent` results
    # verbatim. Set to N > 0 to enable (e.g., 3 means "keep the last 3
    # turns' tool_results intact; truncate older ones"). Default 0 = off.
    LA_COMPRESS_TAIL_AFTER_N: int = int(
        os.getenv("LA_COMPRESS_TAIL_AFTER_N", "0")
    )
    # Per-tool-result truncation budget (chars) when compression is
    # active. 800 chars typically retains the top-level result fields
    # (blended_target, scenarios, summary stats) which the LA needs
    # for downstream reasoning, while dropping the verbose narrative
    # tail. The full result remains accessible to downstream consumers
    # via the `all_tool_results` in-memory dict.
    LA_COMPRESS_TAIL_KEEP_CHARS: int = int(
        os.getenv("LA_COMPRESS_TAIL_KEEP_CHARS", "800")
    )

    # Phase 1 scenario probability calibration (2026-05-22) — replace the
    # universal flat {0.25, 0.50, 0.25} fallback with a per-symbol
    # deterministic baseline computed from screen_scores (momentum,
    # growth, quality), sell-side dispersion, realized vol, beta,
    # revision_momentum_90d, guidance trajectory, and options-flow signal.
    # The researcher's narrative tilt + macro overlay + event overlay
    # continue to layer on TOP of this baseline. Default ON; flip to '0'
    # to fall back to the legacy flat-prior behavior.
    LA_PER_SYMBOL_PRIOR_ENABLED: bool = os.getenv(
        "LA_PER_SYMBOL_PRIOR_ENABLED", "1"
    ).lower() in ("1", "true", "yes")

    # Phase 1 anchor+tilt (2026-05-22) — the Haiku researcher's
    # scenario_probabilities are applied as a BOUNDED tilt (its deviation
    # from flat 25/50/25, capped per-leg at this many pp) ON TOP of the
    # per-symbol baseline anchor, rather than replacing it. 0.12 = ±12pp.
    LA_RESEARCHER_TILT_CAP: float = float(
        os.getenv("LA_RESEARCHER_TILT_CAP", "0.12")
    )

    # Phase 2 scenario probability calibration (2026-05-22) — when on,
    # the per-symbol baseline pulls the IV surface from Polygon's
    # options snapshot endpoint (same call as fetch_options_flow_signal
    # — no new data dep) to feed two forward-looking features:
    #   - ATM IV (30d preferred, 90d fallback) REPLACES backward-looking
    #     vol_1y in the uncertainty axis when available
    #   - 25Δ risk-reversal skew adds a +/- vote to the center axis
    #     (bullish RR = calls more expensive than puts → upside
    #     priced more dearly by professionals → bull tilt)
    # Default OFF until 5-symbol smoke confirms IV percentile and skew
    # behave as expected on real prod data. Flip to '1' after smoke.
    LA_USE_IV_SURFACE: bool = os.getenv(
        "LA_USE_IV_SURFACE", "0"
    ).lower() in ("1", "true", "yes")

    # Live-price overlay for the symbol-detail read path (Phase Q6,
    # 2026-05-13). The Opportunities surface already overlays live
    # close on top of analysis-time prices via
    # `opportunities._refresh_live_prices_and_upside()`. The symbol-
    # detail page (`analyst.get_research`) did NOT, so a frozen
    # snapshot from LA-run-time was rendered indefinitely. Audit of the
    # 8 demo symbols showed drifts up to +33.7% (AMZN $198.79 stored
    # vs $265.82 live). Flag defaults ON; flip to "0" to disable as a
    # kill switch without redeploy.
    LA_LIVE_PRICE_OVERLAY: bool = os.getenv(
        "LA_LIVE_PRICE_OVERLAY", "1",
    ).lower() in {"1", "true", "yes"}

    def validate(self) -> None:
        if not self.NEON_CONN_STR:
            raise RuntimeError("NEON_CONN_STR not set")

        # Only require an API key if you actually turned on LLM usage
        if self.ADVISOR_USE_LLM:
            if not self.ANTHROPIC_API_KEY and not self.OPENAI_API_KEY:
                raise RuntimeError("ADVISOR_USE_LLM=true but no Anthropic or OpenAI API key is set")

        if self.ENABLE_AUTH and not self.SERVICE_API_KEY:
            raise RuntimeError("ENABLE_AUTH=true but SERVICE_API_KEY not set")

        if self.REQUIRE_USER_LOGIN and not self.SUPABASE_URL:
            raise RuntimeError("REQUIRE_USER_LOGIN=true but SUPABASE_URL not set")

        if self.ALLOW_INTERNAL_JOB_BYPASS and not self.INTERNAL_JOB_TOKEN:
            raise RuntimeError("ALLOW_INTERNAL_JOB_BYPASS=true but INTERNAL_JOB_TOKEN not set")

        if self.ALLOW_INSECURE_USER_ID_HEADER and self.ENABLE_AUTH:
            raise RuntimeError(
                "ALLOW_INSECURE_USER_ID_HEADER=true and ENABLE_AUTH=true are mutually exclusive. "
                "Set ALLOW_INSECURE_USER_ID_HEADER=false in any deployment where auth is enabled."
            )

        if self.PLAID_ENABLED or self.SCHWAB_ENABLED or self.SNAPTRADE_ENABLED:
            if not self.BROKER_ENCRYPTION_KEY:
                raise RuntimeError(
                    "BROKER_ENCRYPTION_KEY must be set when PLAID_ENABLED, SCHWAB_ENABLED or SNAPTRADE_ENABLED is true. "
                    "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
                )
            try:
                from cryptography.fernet import Fernet
                Fernet(self.BROKER_ENCRYPTION_KEY.encode())
            except Exception as exc:
                raise RuntimeError(f"BROKER_ENCRYPTION_KEY is not a valid Fernet key: {exc}") from exc


settings = Settings()
