"""Unified Opportunities Engine — Lead Analyst is the only source.

Surfaces symbols whose latest fresh Lead Analyst verdict is POSITIVE.
Quant `universe_scores` is no longer a candidate source (pre-launch
simplification 2026-04-17 — was surfacing symbols whose LA verdict
contradicted the quant view, leading to mislabeled buckets like BMY
NEUTRAL → "high_conviction").

Strict policy:
  - candidate must have analyst_research row with view='POSITIVE'
  - row's model_version must equal 'lead_analyst:v1'
  - row's run_ts must be within LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
"""
from __future__ import annotations

import json as _json
import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from ..core.user_scope import normalize_user_id
from ..db import get_engine
from app.engines.expectations import read_pref

log = logging.getLogger(__name__)

# ── Tunables ─────────────────────────────────────────────────────────────────

OPPORTUNITIES_ENABLED = os.getenv("OPPORTUNITIES_ENABLED", "1").lower() in ("1", "true", "yes")
# Phase Z (2026-04-30) — bumped 7 → 30 days. The 7d cap caused a "rolled
# off the cliff" empty state when a single batch's POSITIVE rows aged
# out overnight. Event-driven re-analysis (every 6h on material price /
# earnings / filing / estimate-revision triggers) already overwrites
# stale-by-event rows, so a 28d POSITIVE row that's still in the pool
# means none of those triggers fired — the verdict is methodologically
# fresh even if calendar-old. Phase 7.23g quality gates apply at any
# age. UI surfaces row freshness via the per-card pill so users still
# see when something is older.
# Phase Q5 (2026-05-12) — read from settings, not directly from os.getenv,
# so the same cutoff applies to the symbol-detail read in
# `analyst.get_research`. Pre-Q5 both call sites read the env var
# independently with different defaults (30 here vs 7 there), producing
# the cutoff-mismatch bug where symbols surfaced on Opportunities but
# the detail page returned None.
from ..core.config import settings as _settings_lookback
LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS = _settings_lookback.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS

# Phase 7.23g — LA-pure ranking. Every component derives from the LA
# row or from user-portfolio layer; screener factor scores are no longer
# an input.
#
# Formula: opportunity_score = Σ (w_i · metric_i_norm) × 100
# Weights (sum to 1.0):
#   conviction      0.40  — LA's self-reported confidence (0-100 → 0-1)
#   expected_return 0.30  — LA's probability-weighted bull return magnitude
#   portfolio_fit   0.15  — personalization layer (sector gap fill)
#   recency         0.10  — LA run_ts age (<=14d → 1.0, linear decay)
#   narrative_depth 0.05  — Phase 7.23 composer guarantee (deterministic 1.0)
#
# methodology_alignment previously leaked screener factor scores into the
# ranking at 0.15 weight; removed in Phase 7.23g. Goal-alignment is a
# separate LLM-scored layer (see goal_alignment.py) used for channel
# assignment, NOT for ranking.
# Phase 7.46 (2026-04-24) — conviction-first rebalance. Previous weights
# (0.40 / 0.30 / 0.15 / 0.10 / 0.05) let a 60%-upside / conviction-42 name
# (LCID) outrank a 20%-upside / conviction-70 name in highest_upside because
# the expected-return term saturated at +50% upside. Shifting 0.10 of weight
# from expected_return → conviction makes the final ranking confidence-
# adjusted while still upside-sensitive. All five weights still sum to 1.0.
W_CONVICTION = 0.50
W_EXPECTED_RETURN = 0.20
W_FIT = 0.15
W_RECENCY = 0.10
W_DEPTH = 0.05

DISCLOSURE_TEXT = (
    "AI-generated analysis for informational purposes only. "
    "Not financial advice. Always do your own research."
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _as_dict(v: Any) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            d = _json.loads(v)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


# ── Portfolio context ────────────────────────────────────────────────────────

def _load_portfolio_context(user_id: str) -> dict[str, Any]:
    """Load holdings + gap analysis. Returns empty context if no portfolio."""
    try:
        from .coverage_slots import diagnose_portfolio_gaps
        gaps = diagnose_portfolio_gaps(user_id, region="us")
    except Exception as e:
        log.warning("opportunities: gap diagnosis failed: %s", e)
        gaps = {"missing_sectors": [], "underweight_sectors": [], "concentration_hhi": 0, "held_symbols": []}

    held_set = set(gaps.get("held_symbols", []))

    # Build sector weights from holdings
    held_sectors: dict[str, float] = {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Try with screen_results JOIN for sector info, fall back to positions-only
            try:
                rows = conn.execute(text("""
                    SELECT p.symbol, p.mkt_value, COALESCE(s.sector, 'Unknown') as sector
                    FROM portfolio_positions p
                    LEFT JOIN screen_results s ON s.symbol = p.symbol AND s.region = 'us'
                    WHERE (p.user_id = :uid OR p.user_id IS NULL) AND p.symbol IS NOT NULL
                """), {"uid": user_id}).fetchall()
            except Exception:
                rows = conn.execute(text("""
                    SELECT symbol, mkt_value, 'Unknown' as sector
                    FROM portfolio_positions
                    WHERE (user_id = :uid OR user_id IS NULL) AND symbol IS NOT NULL
                """), {"uid": user_id}).fetchall()
            total = sum(float(r[1] or 0) for r in rows)
            if total > 0:
                for r in rows:
                    sec = r[2] or "Unknown"
                    held_sectors[sec] = held_sectors.get(sec, 0) + float(r[1] or 0) / total
                    held_set.add(r[0])  # ensure held symbols are captured
    except Exception as e:
        log.warning("opportunities: holdings load failed: %s", e)

    return {
        "held_symbols": held_set,
        "held_sectors": held_sectors,
        "missing_sectors": gaps.get("missing_sectors", []),
        "underweight_sectors": gaps.get("underweight_sectors", []),
        "concentration_hhi": gaps.get("concentration_hhi", 0),
        "has_portfolio": len(held_set) > 0,
    }


# ── Methodology alignment ───────────────────────────────────────────────────

def _load_methodology_context(user_id: str, symbols: list[str], region: str) -> tuple[str, dict[str, float]]:
    """Returns (methodology_name, {symbol: alignment_score 0-1})."""
    methodology = "balanced"
    weights = {"w_growth": 0.2, "w_value": 0.2, "w_quality": 0.2, "w_mom": 0.2, "w_risk": 0.2}
    try:
        from .user_rankings import _resolve_user_methodology
        from .analyst_agent import _SCREENER_METHODOLOGY_WEIGHTS
        methodology = _resolve_user_methodology(user_id, region)
        weights = _SCREENER_METHODOLOGY_WEIGHTS.get(methodology, weights)
    except Exception:
        pass

    # Load factor scores
    factor_scores: dict[str, dict[str, float]] = {}
    if symbols:
        try:
            eng = get_engine()
            with eng.connect() as conn:
                placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
                params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(symbols)}
                params["region"] = region
                rows = conn.execute(text(f"""
                    SELECT symbol, score_growth, score_value, score_quality,
                           score_momentum, score_risk
                    FROM screen_scores
                    WHERE run_ts = (SELECT MAX(run_ts) FROM screen_scores WHERE region = :region)
                      AND region = :region AND symbol IN ({placeholders})
                """), params).fetchall()
                for r in rows:
                    factor_scores[r[0]] = {
                        "score_growth": float(r[1] or 0), "score_value": float(r[2] or 0),
                        "score_quality": float(r[3] or 0), "score_momentum": float(r[4] or 0),
                        "score_risk": float(r[5] or 0),
                    }
        except Exception:
            pass

    # Compute alignment per symbol
    alignment: dict[str, float] = {}
    for sym in symbols:
        f = factor_scores.get(sym)
        if f:
            raw = (
                weights.get("w_growth", 0.2) * f["score_growth"]
                + weights.get("w_value", 0.2) * f["score_value"]
                + weights.get("w_quality", 0.2) * f["score_quality"]
                + weights.get("w_mom", 0.2) * f["score_momentum"]
                - weights.get("w_risk", 0.2) * f["score_risk"]
            )
            alignment[sym] = _clamp((raw + 20) / 100.0, 0.0, 1.0)
        else:
            alignment[sym] = 0.5  # neutral when no data
    return methodology, alignment


# ── Live price refresh ──────────────────────────────────────────────────────

def _refresh_live_prices_and_upside(
    candidates: dict[str, dict[str, Any]],
    region: str = "us",
) -> int:
    """Phase 7.47-followup-3 — re-compute upside_pct against live prices.

    The stored `upside_pct` on each candidate is computed at analysis time:
    `(headline - analysis_price) / analysis_price`. If the live price
    has drifted since the analysis ran, the surfaced "upside" on
    opportunity cards diverges from what the symbol page shows (which
    recomputes against the live price). User-reported example: NVDA
    analysed at $182 → stored upside +64%; live price $208 → symbol
    page shows +44%. Same headline ($298), different denominator.

    This function batch-pulls the latest `market_price_daily` close per
    candidate and replaces `upside_pct` with `(headline - live_price) /
    live_price`. `headline` is the probability-weighted `expected` price
    when present (falling back to `target_base`) — IDENTICAL to the
    analysis-time anchor (analyst.py `headline = exp if exp is not None
    else tb`). Before 2026-06-02 this used `target_base` only, so when the
    bear scenario carried weight (expected << base) the card header
    overstated upside vs the symbol page, the scorecard, and the
    "probability-weighted" tooltip/channel labels. The original snapshot
    is preserved as `upside_pct_at_analysis` for audit / drift telemetry.
    Mutates `candidates` in place. Never raises — leaves the stored value
    untouched when the live price is unavailable.

    Returns the number of candidates whose upside was refreshed.
    """
    if not candidates:
        return 0
    syms = list(candidates.keys())
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        with eng.connect() as conn:
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, close
                    FROM market_price_daily
                    WHERE symbol = ANY(:syms) AND region = :reg
                    ORDER BY symbol, ts DESC
                """), {"syms": syms, "reg": region}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(syms)}
                params["reg"] = region
                # SQLite path used in tests — last close per symbol.
                rows = conn.execute(text(
                    f"SELECT symbol, close FROM market_price_daily "
                    f"WHERE symbol IN ({ph}) AND region = :reg "
                    f"GROUP BY symbol HAVING ts = MAX(ts)"
                ), params).fetchall()
    except Exception as e:
        log.warning("opportunities: live-price refresh query failed: %s", e)
        return 0

    updated = 0
    for r in rows:
        sym = r[0]
        close = r[1]
        if close is None:
            continue
        try:
            live = float(close)
        except (TypeError, ValueError):
            continue
        if live <= 0:
            continue
        c = candidates.get(sym)
        if c is None:
            continue
        tr = c.get("target_range") or {}
        # Prefer the probability-weighted `expected` price (the analysis-time
        # anchor); fall back to `target_base` only when expected is absent.
        headline_raw = None
        if isinstance(tr, dict):
            headline_raw = tr.get("expected")
            if headline_raw is None:
                headline_raw = tr.get("target_base")
        try:
            tb = float(headline_raw) if headline_raw is not None else None
        except (TypeError, ValueError):
            tb = None
        if tb is None or tb <= 0:
            continue
        new_upside = (tb - live) / live
        # Preserve original snapshot for tracking & accuracy audits.
        if "upside_pct_at_analysis" not in c:
            c["upside_pct_at_analysis"] = c.get("upside_pct")
        c["upside_pct"] = round(new_upside, 4)
        c["live_price"] = round(live, 2)
        updated += 1
    return updated


# ── Sector/industry lookup for symbols missing metadata ─────────────────────

def _batch_lookup_sectors(eng: Any, symbols: list[str], region: str) -> dict[str, dict]:
    """Lookup sector, industry, upside_pct from universe_scores or screener tables."""
    if not symbols:
        return {}
    result: dict[str, dict] = {}
    try:
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, sector, industry, upside_pct
                    FROM universe_scores
                    WHERE symbol = ANY(:syms) AND region = :region
                    ORDER BY symbol, run_ts DESC
                """), {"syms": symbols, "region": region}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(symbols)))
                params: dict[str, Any] = {f"s{i}": s for i, s in enumerate(symbols)}
                params["region"] = region
                rows = conn.execute(text(f"""
                    SELECT symbol, sector, industry, upside_pct
                    FROM universe_scores
                    WHERE symbol IN ({ph}) AND region = :region
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                result[r[0]] = {
                    "sector": r[1],
                    "industry": r[2],
                    "upside_pct": float(r[3]) if r[3] is not None else None,
                }

            # Fallback: pull sector from screen_results for any still missing.
            # Previously queried user_screener_rankings, which has no `sector`
            # column (only score columns) — that was a Sentry-firing bug:
            # `column "sector" does not exist`. screen_results carries the
            # canonical sector + industry tags from the screener pass.
            missing = [s for s in symbols if s not in result]
            if missing:
                if is_pg:
                    rows2 = conn.execute(text("""
                        SELECT DISTINCT ON (symbol) symbol, sector, industry
                        FROM screen_results
                        WHERE symbol = ANY(:syms)
                        ORDER BY symbol, run_ts DESC
                    """), {"syms": missing}).fetchall()
                else:
                    ph2 = ", ".join(f":m{i}" for i in range(len(missing)))
                    params2 = {f"m{i}": s for i, s in enumerate(missing)}
                    rows2 = conn.execute(text(f"""
                        SELECT symbol, sector, industry FROM screen_results
                        WHERE symbol IN ({ph2}) GROUP BY symbol
                    """), params2).fetchall()
                for r in rows2:
                    if r[0] not in result:
                        result[r[0]] = {
                            "sector": r[1],
                            "industry": r[2],
                            "upside_pct": None,
                        }
    except Exception as e:
        log.warning("_batch_lookup_sectors failed: %s", e)
    return result


# ── Deep pool (LLM-analyzed symbols) ────────────────────────────────────────

def _load_deep_pool(user_id: str, region: str) -> list[dict[str, Any]]:
    """Load POSITIVE symbols from analyst_research directly.

    Queries analyst_research without requiring analyst_rankings JOIN,
    since batch adversarial runs populate research but not rankings.
    Uses _build_idea_payload() to transform rows into rich idea format.
    """
    try:
        from .analyst import _build_idea_payload, _json_safe as analyst_json_safe

        eng = get_engine()
        with eng.connect() as conn:
            # Phase 7.44 — union the user's own research WITH the
            # 'default' covered-universe pool.
            #
            # Previous behavior: the query scoped to `user_id = :uid`
            # and only fell back to 'default' if the user had ZERO
            # rows. That created a silent bug: as soon as a user
            # triggered even a handful of their own analyses, the
            # pool collapsed to just those rows (observed: a user
            # with 4 personal rows saw "Analyzed 4 of ~2,500 stocks
            # — no strong opportunities"), excluding the ~150 covered-
            # universe rows the nightly cron writes under
            # user_id='default'.
            #
            # New behavior: the latest-run probe checks BOTH uids; if
            # either has rows we proceed. The main SELECT below uses
            # `user_id IN (:uid, 'default')` so users always get the
            # full covered universe plus any additional stocks they
            # personally analyzed. DISTINCT ON (symbol) + ORDER BY
            # run_ts DESC correctly picks the freshest of the two
            # when both exist.
            latest = conn.execute(text(
                "SELECT MAX(run_ts) FROM analyst_research "
                "WHERE user_id IN (:uid, 'default') AND region = :region"
            ), {"uid": user_id, "region": region}).fetchone()

            if not latest or not latest[0]:
                return []

            cutoff = datetime.now(timezone.utc) - timedelta(
                days=LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS)

            # Strict: only fresh Lead Analyst POSITIVE verdicts surface as
            # opportunities. model_version is the canonical 'lead_analyst:v1'
            # (legacy 'analyst.py:v5' and older 'lead_analyst:v2' rows are
            # excluded). DISTINCT ON is PG-specific; use ROW_NUMBER() for
            # SQLite compatibility (test fixtures use SQLite).
            #
            # Phase 7.22:
            # F3 — pick latest-per-symbol FIRST, THEN filter view='POSITIVE'.
            #   Previously `WHERE view='POSITIVE'` was inside the DISTINCT ON
            #   inner SELECT, which meant a symbol could surface via an OLDER
            #   POSITIVE row even after a NEWER LA run had downgraded it
            #   (observed: BMY surfacing as POSITIVE when latest verdict is
            #   NEUTRAL). The inversion enforces "latest verdict must be
            #   POSITIVE" — no stale-verdict leakage.
            # F4 — require a usable target. Rows with view=POSITIVE but no
            #   upside_pct AND no target_range.target_base render as
            #   "Dawo has not published a price target" on the UI. Filter
            #   them out so every surfaced opp has an actionable number.
            # Phase 7.22/F7: also exclude rows whose `thesis` starts with a
            # known LLM-error pattern (Phase 7.22/F6 blocks future persistence
            # but 417 historical rows still exist with these placeholder
            # theses). These rows can have view=POSITIVE from the fallback
            # default but no real analysis. Pattern-match on the thesis
            # preamble — case-insensitive because prod has both sanitized
            # and un-sanitized versions.
            _THESIS_EXCLUDE_CLAUSE = """
                AND thesis NOT ILIKE 'analysis temporarily unavailable%'
                AND thesis NOT ILIKE 'adjudication unavailable%'
                AND thesis NOT ILIKE 'analysis failed:%'
                AND thesis NOT ILIKE 'bull analysis unavailable%'
                AND thesis NOT ILIKE 'bear analysis unavailable%'
            """
            # SQLite doesn't support ILIKE; use LIKE with lower(thesis).
            _THESIS_EXCLUDE_CLAUSE_SQLITE = """
                AND lower(thesis) NOT LIKE 'analysis temporarily unavailable%'
                AND lower(thesis) NOT LIKE 'adjudication unavailable%'
                AND lower(thesis) NOT LIKE 'analysis failed:%'
                AND lower(thesis) NOT LIKE 'bull analysis unavailable%'
                AND lower(thesis) NOT LIKE 'bear analysis unavailable%'
            """
            # Phase 7.23g — enforce "latest-version LA" quality contract on
            # every opportunity. Three requirements:
            #   1. Phase 7.23 narrative composer ran successfully
            #      (checklist_json->>'_narrative_source' = 'llm_post_reconcile')
            #      → guarantees prose matches reconciled numbers.
            #   2. Phase 7.5+ scenario pipeline authored scenarios
            #      (checklist_json->'per_scenario_assumptions' IS NOT NULL)
            #      → guarantees probability-weighted reasoning with named
            #      catalysts per scenario.
            #   3. Standard freshness / view / thesis / target filters (existing).
            #
            # During the Phase 7.23f re-run rollout the surface may be shorter
            # than usual — intentional. Only rows with the full Phase 7.23
            # contract surface as opportunities.
            # Phase 7.23g gate accepts BOTH llm_post_reconcile (happy path)
            # AND canonical_template (deterministic fallback). Both are
            # LA-consistent by construction: the LLM path grounds prose in
            # reconciled anchors; the template path is a formula from the
            # same anchors. What we REJECT is agent_draft_fallback and
            # error_fallback — those are potentially drifted prose.
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                # SQLite test fixtures — JSON path syntax differs.
                sql = f"""
                    SELECT * FROM (
                        SELECT *,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY {read_pref.mv_prefer_order()}run_ts DESC) AS _rn
                        FROM analyst_research
                        WHERE run_ts >= :cutoff
                          AND user_id IN (:uid, 'default') AND region = :region
                          AND {read_pref.mv_filter()}
                          AND thesis IS NOT NULL AND thesis != ''
                          {_THESIS_EXCLUDE_CLAUSE_SQLITE}
                          AND json_extract(checklist_json, '$._narrative_source') IN ('llm_post_reconcile', 'canonical_template')
                          AND json_extract(checklist_json, '$.per_scenario_assumptions') IS NOT NULL
                    ) sub
                    WHERE _rn = 1
                      AND view = 'POSITIVE'
                      AND (
                        upside_pct IS NOT NULL
                        OR json_extract(target_range, '$.target_base') IS NOT NULL
                      )
                    ORDER BY conviction DESC
                    LIMIT 200
                """
            else:
                sql = f"""
                    SELECT * FROM (
                        SELECT DISTINCT ON (symbol) *
                        FROM analyst_research
                        WHERE run_ts >= :cutoff
                          AND user_id IN (:uid, 'default') AND region = :region
                          AND {read_pref.mv_filter()}
                          AND thesis IS NOT NULL AND thesis != ''
                          {_THESIS_EXCLUDE_CLAUSE}
                          AND (checklist_json->>'_narrative_source') IN ('llm_post_reconcile', 'canonical_template')
                          AND (checklist_json->'per_scenario_assumptions') IS NOT NULL
                        ORDER BY symbol, {read_pref.mv_prefer_order()}run_ts DESC
                    ) latest
                    WHERE view = 'POSITIVE'
                      AND (
                        upside_pct IS NOT NULL
                        OR (target_range ->> 'target_base') IS NOT NULL
                      )
                    ORDER BY conviction DESC NULLS LAST
                    LIMIT 200
                """
            rows = conn.execute(text(sql), {
                "cutoff": cutoff, "uid": user_id, "region": region,
            }).mappings().all()

        # Enrich with sector/industry from universe_scores or user_screener_rankings
        deep_syms = [dict(r)["symbol"] for r in rows]
        sector_map = _batch_lookup_sectors(eng, deep_syms, region)

        ideas = []
        for r in rows:
            row = dict(r)
            sym = row.get("symbol", "")
            # Parse checklist_json if it's a string
            ck = row.get("checklist_json")
            if isinstance(ck, str):
                try:
                    row["checklist_json"] = _json.loads(ck)
                except Exception:
                    row["checklist_json"] = {}
            # Parse other JSON fields that _build_idea_payload expects
            for jf in ("price_snapshot", "target_range"):
                val = row.get(jf)
                if isinstance(val, str):
                    try:
                        row[jf] = _json.loads(val)
                    except Exception:
                        pass
            # Inject sector from universe_scores if missing
            if not row.get("sector") and sym in sector_map:
                row["sector"] = sector_map[sym].get("sector")
                row["industry"] = sector_map[sym].get("industry")

            idea = _build_idea_payload(row)
            # Carry over sector/industry tag from universe_scores when LA row
            # didn't have it — metadata only, not a ranking input.
            if not idea.get("sector") and sym in sector_map:
                idea["sector"] = sector_map[sym].get("sector")
                idea["industry"] = sector_map[sym].get("industry")
            # Phase 7.23g — do NOT backfill upside_pct from universe_scores.
            # LA is the single source of truth for ranking numbers. If LA
            # didn't publish a target, the SQL filter (`upside_pct IS NOT
            # NULL OR target_range.target_base IS NOT NULL`) already
            # excludes the row. Any fallback from screener tables leaks
            # upstream scores into the LA-pure ranking contract.

            idea["_source"] = "analyst_pipeline"
            idea["_data_depth"] = "deep"
            ideas.append(idea)

        log.info("opportunities: deep pool loaded %d POSITIVE symbols (cutoff=%s)", len(ideas), cutoff)
        return ideas
    except Exception as e:
        log.warning("opportunities: deep pool failed: %s", e)
        return []


# ── Wide pool (quant-scored universe) ────────────────────────────────────────

def _load_wide_pool(region: str) -> list[dict[str, Any]]:
    """Load top POSITIVE symbols from universe_scores."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Check table exists
            try:
                conn.execute(text("SELECT 1 FROM universe_scores LIMIT 1"))
            except Exception:
                return []

            rows = conn.execute(text("""
                SELECT symbol, sector, industry, score_composite, market_cap,
                       upside_pct, conviction, view, pe_fwd, fcf_yield,
                       growth_rate, vol_1y, run_ts
                FROM universe_scores
                WHERE view = 'POSITIVE' AND region = :region
                  AND run_ts = (SELECT MAX(run_ts) FROM universe_scores WHERE region = :region)
                ORDER BY score_composite DESC
                LIMIT :lim
            """), {"region": region, "lim": WIDE_POOL_LIMIT}).mappings().all()

            candidates = []
            for r in rows:
                candidates.append({
                    "symbol": r["symbol"],
                    "sector": r.get("sector"),
                    "industry": r.get("industry"),
                    "market_cap": float(r["market_cap"]) if r.get("market_cap") else None,
                    "conviction": float(r["conviction"]) if r.get("conviction") else 50,
                    "upside_pct": float(r["upside_pct"]) if r.get("upside_pct") else None,
                    "view": r.get("view", "POSITIVE"),
                    "summary": None,
                    "why_now": None,
                    "pe_fwd": float(r["pe_fwd"]) if r.get("pe_fwd") else None,
                    "fcf_yield": float(r["fcf_yield"]) if r.get("fcf_yield") else None,
                    "growth_rate": float(r["growth_rate"]) if r.get("growth_rate") else None,
                    "last_updated": r["run_ts"].isoformat() if hasattr(r.get("run_ts"), "isoformat") else str(r.get("run_ts") or ""),
                    "_source": "universe_scorer",
                    "_data_depth": "quant",
                })
            return candidates
    except Exception as e:
        log.warning("opportunities: wide pool failed: %s", e)
        return []


# ── Enrichment for quant-only symbols ────────────────────────────────────────

def _enrich_sell_side(candidates: dict[str, dict], eng: Any) -> None:
    """Attach `sell_side_consensus` to every candidate (deep + quant) from
    sell_side_ratings. The opportunity card's Dawo↔Street comparison row
    needs the rating + counts + target_mean to render; without this the
    Street row hides on all cards.

    Picks the latest row per symbol (by fetched_at desc) and exposes both
    bucket counts and the average price target so the frontend can compute
    buy-share + target-upside locally."""
    syms = list(candidates.keys())
    if not syms:
        return
    try:
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol,
                           strong_buy_count, buy_count, hold_count, sell_count, strong_sell_count,
                           consensus_rating, target_mean, target_low, target_high
                    FROM sell_side_ratings
                    WHERE symbol = ANY(:syms)
                    ORDER BY symbol, fetched_at DESC
                """), {"syms": syms}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(syms)))
                params = {f"s{i}": s for i, s in enumerate(syms)}
                rows = conn.execute(text(f"""
                    SELECT symbol,
                           strong_buy_count, buy_count, hold_count, sell_count, strong_sell_count,
                           consensus_rating, target_mean, target_low, target_high
                    FROM sell_side_ratings
                    WHERE symbol IN ({ph})
                """), params).fetchall()
        from .consensus_engine import _consensus_target_degenerate
        for r in rows:
            sym = r[0]
            if sym not in candidates:
                continue
            rating_val = float(r[6]) if r[6] is not None else None
            # Map 1-5 scale → label. Higher = more bullish (Finnhub convention).
            rating_label: str | None
            if rating_val is None:
                rating_label = None
            elif rating_val >= 4.5:
                rating_label = "Strong Buy"
            elif rating_val >= 3.5:
                rating_label = "Buy"
            elif rating_val >= 2.5:
                rating_label = "Hold"
            elif rating_val >= 1.5:
                rating_label = "Sell"
            else:
                rating_label = "Strong Sell"
            # Drop a degenerate (zero-dispersion, e.g. $735/$735/$735) FMP triad
            # so the opportunities surface never shows a corrupt consensus
            # target. The rating mix on the same row stays valid. (cols:
            # target_mean=r[7], target_low=r[8], target_high=r[9])
            _tm, _tl, _th = r[7], r[8], r[9]
            _n = int(r[1] or 0) + int(r[2] or 0) + int(r[3] or 0) + int(r[4] or 0) + int(r[5] or 0)
            if _consensus_target_degenerate(_tm, _th, _tl, _n or None):
                _tm = _tl = _th = None
            candidates[sym]["sell_side_consensus"] = {
                "rating": rating_label,
                "consensus_rating": rating_val,
                "strong_buy_count": int(r[1] or 0),
                "buy_count": int(r[2] or 0),
                "hold_count": int(r[3] or 0),
                "sell_count": int(r[4] or 0),
                "strong_sell_count": int(r[5] or 0),
                "target_mean": float(_tm) if _tm is not None else None,
                "target_low": float(_tl) if _tl is not None else None,
                "target_high": float(_th) if _th is not None else None,
            }
    except Exception as e:
        log.warning("opportunities: sell-side enrichment failed: %s", e)


def _enrich_quant_candidates(candidates: dict[str, dict], eng: Any) -> None:
    """Add sell-side, forensic, insider data to quant-only candidates in-place."""
    quant_syms = [sym for sym, c in candidates.items() if c.get("data_depth") == "quant"]
    if not quant_syms:
        return
    try:
        with eng.connect() as conn:
            is_pg = conn.engine.dialect.name != "sqlite"

            # Sell-side ratings
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol,
                           buy_count, hold_count, sell_count, consensus_rating
                    FROM sell_side_ratings WHERE symbol = ANY(:syms)
                    ORDER BY symbol, fetched_at DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                ph = ", ".join(f":s{i}" for i in range(len(quant_syms)))
                params = {f"s{i}": s for i, s in enumerate(quant_syms)}
                rows = conn.execute(text(f"""
                    SELECT symbol, buy_count, hold_count, sell_count, consensus_rating
                    FROM sell_side_ratings WHERE symbol IN ({ph})
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    candidates[sym]["sell_side_consensus"] = {
                        "buy_count": r[1], "hold_count": r[2],
                        "sell_count": r[3], "consensus_rating": float(r[4]) if r[4] else None,
                    }
                    if candidates[sym]["data_depth"] == "quant":
                        candidates[sym]["data_depth"] = "enriched"

            # Forensic flags
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, piotroski_f, beneish_m
                    FROM forensic_signals WHERE symbol = ANY(:syms)
                    ORDER BY symbol, run_ts DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                rows = conn.execute(text(f"""
                    SELECT symbol, piotroski_f, beneish_m
                    FROM forensic_signals WHERE symbol IN ({ph})
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    flags = []
                    if r[1] is not None and r[1] >= 7:
                        flags.append(f"Piotroski F-score: {r[1]}")
                    if r[2] is not None and r[2] < -2.22:
                        flags.append("Beneish: low manipulation risk")
                    if flags:
                        candidates[sym]["forensic_flags"] = flags
                        if candidates[sym]["data_depth"] == "quant":
                            candidates[sym]["data_depth"] = "enriched"

            # Short interest (for contrarian channel)
            if is_pg:
                rows = conn.execute(text("""
                    SELECT DISTINCT ON (symbol) symbol, short_interest_pct
                    FROM insider_signals WHERE symbol = ANY(:syms) AND short_interest_pct IS NOT NULL
                    ORDER BY symbol, run_ts DESC
                """), {"syms": quant_syms}).fetchall()
            else:
                rows = conn.execute(text(f"""
                    SELECT symbol, short_interest_pct
                    FROM insider_signals WHERE symbol IN ({ph}) AND short_interest_pct IS NOT NULL
                    GROUP BY symbol
                """), params).fetchall()
            for r in rows:
                sym = r[0]
                if sym in candidates:
                    candidates[sym]["_short_interest_pct"] = float(r[1]) if r[1] else 0

    except Exception as e:
        log.warning("opportunities: enrichment failed: %s", e)


# ── Scoring ──────────────────────────────────────────────────────────────────

def _score_opportunity(
    c: dict[str, Any],
    portfolio: dict[str, Any],
) -> float:
    """Phase 7.23g — LA-pure opportunity score (0-100).

    Every input except portfolio_fit (user layer) comes directly from the
    LA row. Screener-sourced methodology_alignment removed — it was
    contaminating the ranking with upstream factor scores at 0.15 weight.

    Formula:
      score = 100 × (
        0.40·conviction_norm         (LA conviction 0-100)
        + 0.30·expected_return_norm  (LA probability-weighted return)
        + 0.15·portfolio_fit_norm    (personalization, sector gap fill)
        + 0.10·recency_norm          (LA run_ts age, 14d decay)
        + 0.05·depth_norm            (Phase 7.23 contract bonus, constant 1.0
                                       for rows that passed the quality gate)
      )
    """
    sym = c.get("symbol", "")

    # 1. Conviction (0-1)
    conviction = float(c.get("conviction") or 50)
    conviction_norm = _clamp(conviction / 100.0, 0.0, 1.0)

    # 2. Expected return — probability-weighted upside magnitude.
    #    Prefer LA's own upside_pct (fraction). Fall back to
    #    (target_base - current) / current when upside_pct is missing.
    #    50% expected return normalizes to 1.0; scaled linearly below that.
    upside = c.get("upside_pct")
    if not isinstance(upside, (int, float)) or upside is None:
        tr = c.get("target_range") or {}
        tb = tr.get("target_base") if isinstance(tr, dict) else None
        current = (c.get("price_snapshot") or {}).get("price") if isinstance(c.get("price_snapshot"), dict) else None
        current = current or c.get("price")
        if isinstance(tb, (int, float)) and isinstance(current, (int, float)) and current > 0:
            upside = (tb - current) / current
        else:
            upside = 0.0
    expected_return_norm = _clamp(float(upside) * 2.0, 0.0, 1.0)

    # 3. Portfolio fit (0-1) — BONUS, not a filter. Personalization layer.
    fit = 0.0
    sector = c.get("sector", "")
    held = sym in portfolio.get("held_symbols", set())
    if not held:
        fit += 0.15  # baseline: any new position has diversification value
        if sector in portfolio.get("missing_sectors", []):
            fit += 0.40
        elif sector in portfolio.get("underweight_sectors", []):
            fit += 0.25
        if portfolio.get("concentration_hhi", 0) > 1500 and sector not in portfolio.get("held_sectors", {}):
            fit += 0.20
    fit_norm = _clamp(fit, 0.0, 1.0)

    # 4. Recency (0-1): 14d decay from run_ts.
    recency_norm = 0.5  # default when parse fails
    updated = c.get("last_updated")
    if updated:
        try:
            if isinstance(updated, str):
                from dateutil.parser import parse as _parse_dt
                dt = _parse_dt(updated)
            else:
                dt = updated
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days_old = (datetime.now(timezone.utc) - dt).total_seconds() / 86400
            recency_norm = _clamp(1.0 - days_old / 14.0, 0.0, 1.0)
        except Exception:
            pass

    # 5. Depth bonus (0-1): Phase 7.23 contract guarantee. Rows reaching
    # _score_opportunity have already passed the quality gate (narrative
    # composer + scenario pipeline), so this is effectively a constant
    # for all candidates. Kept as a weight so the scheme can degrade
    # gracefully if the gate is relaxed in the future.
    depth_norm = 1.0 if c.get("data_depth") == "deep" else 0.5

    score = (
        W_CONVICTION * conviction_norm
        + W_EXPECTED_RETURN * expected_return_norm
        + W_FIT * fit_norm
        + W_RECENCY * recency_norm
        + W_DEPTH * depth_norm
    ) * 100.0

    return round(_clamp(score, 0, 100), 1)


# ── Channel assignment ───────────────────────────────────────────────────────

# Phase 7.23g — channel taxonomy rewrite.
#
# New channels (priority-ordered for assignment):
#   1. goal_alignment — LLM-judged fit with user methodology/timeline/risk
#   2. portfolio_fit  — fills sector/concentration gaps in user's holdings
#   3. contrarian     — POSITIVE despite bearish market signals
#   4. highest_upside — DEFAULT: LA-POSITIVE with strong expected return
#
# Dropped:
#   - momentum (technical-chasing contradicts fundamental research pitch)
#   - high_conviction (renamed to highest_upside, now driven by expected
#     return magnitude — probability-weighted bull-case return — not by
#     the analyst's self-reported confidence alone)
#   - portfolio_fit as silent fallback for uncategorized low-conviction
#     opps (caused the channel monoculture observed in Phase 7.7 eval)

# Conviction floor for highest_upside bucket. Below this, we don't even
# surface the row in the "upside" channel — it just doesn't have enough
# LA confidence behind it to lead with.
_HIGHEST_UPSIDE_CONV_FLOOR = 55.0
# Expected-return floor (probability-weighted upside from current) to
# qualify for highest_upside. Below this, conviction alone isn't reason
# to surface a candidate at top of list.
_HIGHEST_UPSIDE_RETURN_FLOOR = 0.10


def _assign_channel(
    c: dict[str, Any],
    portfolio: dict[str, Any],
    goal_alignment: dict[str, Any] | None = None,
) -> tuple[str, str] | None:
    """Assign an LA-POSITIVE candidate to one of four channels, or None to drop.

    Priority: goal_alignment > portfolio_fit > contrarian > highest_upside.

    Phase 7.46 (2026-04-24) — returns `None` when a candidate falls through
    all three narrow channels AND fails the highest_upside floors (conviction
    < 55 OR |upside| < 10%). Caller must filter None results out of the final
    opportunity list. Before this fix, highest_upside was a silent default
    bucket that surfaced low-conviction picks like LCID (conv=42, upside=60%)
    at the top of the list, contradicting the "POSITIVE with confidence"
    promise. The existing `_HIGHEST_UPSIDE_CONV_FLOOR`/`_RETURN_FLOOR`
    constants (defined in Phase 7.23g) are now wired in.
    """
    conviction = float(c.get("conviction") or 0)
    upside_pct = float(c.get("upside_pct") or 0)
    fit_score = float(c.get("portfolio_fit_score") or 0)
    short_int = float(c.get("_short_interest_pct") or 0)

    # 0. IPO WINDOW — highest priority when source is ipo_analyst
    if c.get("is_ipo") and conviction >= 50:
        ipo_status = c.get("ipo_status", "upcoming")
        days_since = c.get("days_since_ipo", 0)
        pricing_view = c.get("pricing_view", "")
        if ipo_status == "upcoming" or days_since == 0:
            return ("ipo_upcoming", f"IPO expected {c.get('ipo_date') or c.get('cal_ipo_date', 'soon')}")
        elif days_since <= 7:
            return ("ipo_new", f"IPO'd {days_since}d ago, {pricing_view} pricing")
        else:
            days_lock = c.get("days_to_lockup")
            lock_str = f", lockup in {days_lock}d" if days_lock else ""
            return ("ipo_tracking", f"Day {days_since} post-IPO{lock_str}")

    # Extract momentum signal label (used only by contrarian check now).
    signals = c.get("signals") or {}
    momentum_label = ""
    if isinstance(signals, dict):
        mom = signals.get("price_momentum_signal")
        if isinstance(mom, dict):
            momentum_label = str(mom.get("label", ""))
        elif isinstance(mom, str):
            momentum_label = mom

    # 1. GOAL_ALIGNMENT — LLM-judged fit with user's declared profile.
    #    Only surfaces when aligned=True (score >= threshold, default 0.60).
    #    Rationale from Haiku flows into the channel_reason.
    if goal_alignment and goal_alignment.get("aligned"):
        rationale = (goal_alignment.get("rationale") or "").strip()
        if rationale:
            return ("goal_alignment", rationale)
        return ("goal_alignment",
                f"Aligns with your strategy (score {goal_alignment.get('score', 0):.2f})")

    # 2. PORTFOLIO_FIT — legitimate diversification value. Must have
    #    substantive fit_score (>= 40); no silent fallback at low values.
    if fit_score >= 40:
        tags = c.get("portfolio_tags", []) or []
        return ("portfolio_fit", tags[0] if tags else "Fills portfolio gap")

    # 3. CONTRARIAN — POSITIVE despite market pessimism. Requires meaningful
    #    conviction (>=55) AND an actual bearish signal.
    if conviction >= 55 and (
        short_int > 8.0
        or momentum_label in ("weak", "negative", "deteriorating")
    ):
        parts: list[str] = []
        if short_int > 8.0:
            parts.append(f"{short_int:.0f}% short interest")
        if momentum_label in ("weak", "negative", "deteriorating"):
            parts.append("negative momentum")
        return ("contrarian", f"POSITIVE despite {', '.join(parts)}")

    # 4. HIGHEST_UPSIDE — catch-all. Any POSITIVE-view candidate that
    #    didn't match a more specific channel lands here as
    #    informational. The downstream `_is_surface_qualified` gate
    #    (positive live-refresh upside + POSITIVE view) decides what
    #    actually surfaces; channels are now just informational tags.
    #
    #    Phase 7.46's conviction (>=55) + return-floor (>=10%) gating
    #    is retired 2026-05-20. Surfacing is no longer a function of
    #    channel matching; it's purely positive-upside + UNDERVALUED.
    upside_str = f"{upside_pct*100:+.0f}%" if upside_pct else "positive"
    return ("highest_upside",
            f"Expected {upside_str} upside, conviction {conviction:.0f}")


# ── Portfolio tags ───────────────────────────────────────────────────────────

def _compute_portfolio_tags(c: dict[str, Any], portfolio: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    sector = c.get("sector", "")
    held_sectors = portfolio.get("held_sectors", {})

    if sector in portfolio.get("missing_sectors", []):
        tags.append(f"Fills {sector} gap")
    elif sector in portfolio.get("underweight_sectors", []):
        tags.append(f"Strengthens underweight {sector}")
    elif held_sectors.get(sector, 0) > 0.20:
        pct = held_sectors[sector]
        tags.append(f"Strong conviction despite {pct:.0%} {sector} weight")

    if portfolio.get("concentration_hhi", 0) > 1500 and sector not in held_sectors:
        tags.append("Reduces portfolio concentration")

    return tags


# ── Main entry point ─────────────────────────────────────────────────────────

def get_unified_opportunities(
    user_id: str,
    region: str = "us",
    limit: int = 20,
) -> dict[str, Any]:
    """Unified opportunities: merge deep + wide pools, score, categorize, return."""
    if not OPPORTUNITIES_ENABLED:
        return {"ok": True, "opportunities": [], "skipped": True}

    uid = normalize_user_id(user_id)

    # 1. Single source: fresh Lead Analyst POSITIVE verdicts.
    #    Pre-2026-04-17 also merged a quant `wide_pool` from universe_scores
    #    which surfaced symbols whose LA verdict contradicted the quant view
    #    (BMY NEUTRAL → "high_conviction" via fallback rule). Removed.
    deep_ideas = _load_deep_pool(uid, region)

    candidates: dict[str, dict[str, Any]] = {}
    for idea in deep_ideas:
        sym = idea.get("symbol")
        if sym:
            idea["data_depth"] = "deep"
            idea["source"] = "lead_analyst"
            candidates[sym] = idea

    # IPO pool — POSITIVE IPO research rows surface alongside LA ideas
    try:
        from .ipo_analyst import get_ipo_research_for_opportunities
        ipo_ideas = get_ipo_research_for_opportunities(region=region)
        for idea in ipo_ideas:
            sym = idea.get("symbol")
            if sym and sym not in candidates:
                idea["data_depth"] = "deep"
                idea["source"] = "ipo_analyst"
                idea["is_ipo"] = True
                candidates[sym] = idea
    except Exception as _ipo_e:
        log.debug("opportunities: IPO pool load failed (non-fatal): %s", _ipo_e)

    if not candidates:
        return {"ok": True, "opportunities": [],
                "meta": {"deep_analyzed_count": 0,
                         "reason": "no_lead_analyst_positive"}}

    # 2b. Tag ETFs with asset_type so frontend can distinguish
    try:
        etf_syms = set(candidates.keys())
        eng = get_engine()
        with eng.connect() as conn:
            etf_rows = conn.execute(text(
                "SELECT symbol, asset_class FROM etf_reference "
                "WHERE symbol = ANY(:syms)"
            ), {"syms": list(etf_syms)}).fetchall()
        etf_map = {r[0]: r[1] for r in etf_rows}
        for sym, cls in etf_map.items():
            if sym in candidates:
                at = "equity_etf" if cls == "Equity" else "bond_etf" if cls in ("Bond", "Fixed Income") else "cash_etf" if cls == "Money Market" else "alternative"
                candidates[sym]["asset_type"] = at
    except Exception as e:
        log.debug("opportunities: etf tagging failed (non-fatal): %s", e)

    # 2c. Phase 7.47-followup-3 — refresh upside_pct against live prices.
    # Stored values are from analysis time; without this, opportunity
    # cards show stale "upside" that drifts from what the symbol page
    # displays once price moves materially. Mutates candidates in-place;
    # original snapshot preserved as `upside_pct_at_analysis`.
    refreshed = _refresh_live_prices_and_upside(candidates, region=region)

    # 2d. Attach sell-side consensus to every candidate so the
    # opportunity card's Dawo↔Street comparison row can render. The
    # prior `_enrich_quant_candidates` helper only ran on quant rows
    # (and wasn't even wired into the flow), leaving deep LA rows
    # without sell-side metadata.
    try:
        _enrich_sell_side(candidates, get_engine())
    except Exception as _ss_e:
        log.debug("opportunities: sell-side enrichment skipped: %s", _ss_e)
    if refreshed:
        log.info("opportunities: refreshed live upside for %d/%d candidates",
                 refreshed, len(candidates))

    # 3. Load portfolio context
    portfolio = _load_portfolio_context(uid)

    # 4. Load user profile for goal_alignment scoring (methodology, goals,
    #    risk, timeline). Empty dict if user hasn't configured goals →
    #    goal_alignment layer short-circuits without an LLM call.
    try:
        from .goal_alignment import load_user_profile, batch_score_alignment
        user_profile = load_user_profile(uid, region=region)
    except Exception as _up_e:
        log.debug("opportunities: user profile load failed: %s", _up_e)
        user_profile = {}
        batch_score_alignment = None  # type: ignore[assignment]

    # 5. (methodology_alignment) — deprecated in Phase 7.23g. The old
    # `_load_methodology_context` pulled factor scores from `screen_scores`
    # (upstream screener) and blended them into opportunity_score at 0.15
    # weight; that contaminated the LA-pure ranking. Kept as a field on
    # the payload for transparency/debug, but ZERO weight in ranking.
    methodology = user_profile.get("methodology", "balanced")

    # 6. Score + tag. (goal_alignment run in a separate pass below so we
    # only call the Haiku judge on symbols that didn't already qualify
    # for portfolio_fit or contrarian — saves cost on obvious buckets.)
    held_set = portfolio.get("held_symbols", set())
    for sym, c in candidates.items():
        c["held"] = sym in held_set
        c["portfolio_tags"] = _compute_portfolio_tags(c, portfolio)
        c["portfolio_fit_score"] = round(
            _score_fit_component(c, portfolio) * 100, 1
        )
        c["methodology"] = methodology
        c["opportunity_score"] = _score_opportunity(c, portfolio)

    # 7. Goal alignment pass. Only scored for candidates NOT already
    # qualifying for portfolio_fit (fit>=40) or contrarian (conviction>=55
    # AND bearish signal). This avoids spending Haiku tokens on rows that
    # already have a sharper channel.
    goal_scores: dict[str, dict[str, Any]] = {}
    if batch_score_alignment and user_profile:
        eligible_for_goal_scoring = {}
        for sym, c in candidates.items():
            if c.get("held"):
                continue
            # skip if already qualifies for a sharper channel
            if c.get("portfolio_fit_score", 0) >= 40:
                continue
            short_int = float(c.get("_short_interest_pct") or 0)
            sigs = c.get("signals") or {}
            mom_lbl = ""
            if isinstance(sigs, dict):
                m = sigs.get("price_momentum_signal")
                if isinstance(m, dict):
                    mom_lbl = str(m.get("label", ""))
            if float(c.get("conviction") or 0) >= 55 and (
                short_int > 8.0 or mom_lbl in ("weak", "negative", "deteriorating")
            ):
                continue
            eligible_for_goal_scoring[sym] = c
        try:
            goal_scores = batch_score_alignment(
                list(eligible_for_goal_scoring.values()), user_profile,
            )
        except Exception as _ga_e:
            log.warning("opportunities: goal_alignment batch failed: %s", _ga_e)

    # 8. Channel assignment with goal_alignment input.
    #    Phase 7.46 — _assign_channel can now return None when a candidate
    #    fails both the conviction and return floors for highest_upside.
    #    Mark dropped candidates with _dropped=True so the sort step filters
    #    them out. We don't delete in-place because we also want the count
    #    of dropped vs surfaced for telemetry.
    dropped_below_floor = 0
    for sym, c in candidates.items():
        ga = goal_scores.get(sym)
        if ga and ga.get("_ok"):
            c["goal_alignment"] = {
                "score": ga.get("score"),
                "aligned": ga.get("aligned"),
                "rationale": ga.get("rationale"),
            }
        result = _assign_channel(c, portfolio, goal_alignment=ga)
        if result is None:
            c["_dropped"] = True
            dropped_below_floor += 1
            continue
        channel, reason = result
        c["channel"] = channel
        c["channel_reason"] = reason

    # 9. Surface gate — 2026-05-20.
    #    The Lead Analyst stamps `view='POSITIVE'` at run-time. Live price
    #    moves between LA runs can flip the live-refreshed `upside_pct`
    #    negative even though `view` remains POSITIVE in the row. Cards
    #    with a NEGATIVE upside + UNDERVALUED chip read as a bug to
    #    users (and arguably are a regulatory-risk surface), so we drop
    #    them here — after the live-price refresh + channel routing —
    #    and never expose them.
    def _is_surface_qualified(c: dict) -> bool:
        upside = c.get("upside_pct")
        view = (c.get("view") or "").upper()
        return (
            isinstance(upside, (int, float))
            and upside > 0
            and view == "POSITIVE"
        )

    eligible = [
        c for c in candidates.values()
        if not c.get("held") and not c.get("_dropped")
    ]
    qualified = [c for c in eligible if _is_surface_qualified(c)]
    dropped_negative_or_neutral = len(eligible) - len(qualified)

    # 10. Sort qualified set by live `upside_pct` DESC and slice to limit.
    #     2026-05-20: default-sort key flipped from `opportunity_score`
    #     to `upside_pct` to match the user's mental model ("show me the
    #     names with the biggest potential first"). The composite score
    #     stays on each candidate for the frontend's optional sort modes.
    ranked = sorted(
        qualified,
        key=lambda x: float(x.get("upside_pct") or 0),
        reverse=True,
    )[:limit]

    # 11. Build channel index.
    channels: dict[str, list[str]] = {}
    for c in ranked:
        ch = c.get("channel", "highest_upside")
        channels.setdefault(ch, []).append(c.get("symbol", ""))

    # 12. Clean internal fields before returning
    for c in ranked:
        for k in ("_source", "_data_depth", "_short_interest_pct"):
            c.pop(k, None)

    # 12b. Attach company names from universe_us (best-effort, one batch query).
    try:
        syms = [c.get("symbol") for c in ranked if c.get("symbol")]
        if syms:
            from sqlalchemy import bindparam
            stmt = text("SELECT symbol, name FROM universe_us WHERE symbol IN :syms") \
                .bindparams(bindparam("syms", expanding=True))
            with get_engine().connect() as _nc:
                _rows = _nc.execute(stmt, {"syms": syms}).fetchall()
            _names = {r[0]: r[1] for r in _rows if r[1]}
            for c in ranked:
                nm = _names.get(c.get("symbol"))
                if nm:
                    c["name"] = nm
    except Exception as _e:
        log.debug("opportunities name-enrich failed: %s", _e)

    return _json_safe({
        "ok": True,
        "opportunities": ranked,
        "channels": channels,
        "meta": {
            "deep_analyzed_count": len(candidates),
            "dropped_below_floor": dropped_below_floor,  # Phase 7.46 (now ~always 0 after channel relaxation)
            "dropped_negative_or_neutral": dropped_negative_or_neutral,  # 2026-05-20
            "user_methodology": methodology,
            "has_portfolio": portfolio.get("has_portfolio", False),
        },
        "disclosure": DISCLOSURE_TEXT,
    })


def get_compact_opportunities_for_context(
    user_id: str | None = None,
    region: str = "us",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return a slim list of top opportunities suitable for LLM context injection.

    Strips heavy fields (bull/bear cases, probability distributions, evidence)
    and keeps only what the LLM needs to reference opportunities in conversation.
    """
    # D8 (2026-05-21) — added `run_ts` + `verdict_age_days` so the chat
    # advisor can surface staleness to the user and trigger refresh on
    # "revise/latest/update" keywords. Without this, the chat returned
    # the same numbers across turns even when the user explicitly asked
    # for fresh data (LCID +144% → -22% case).
    _KEEP = {
        "symbol", "sector", "asset_type", "held",
        "opportunity_score", "channel", "channel_reason",
        "conviction", "upside_pct", "summary", "why_now",
        "portfolio_fit_score", "portfolio_tags",
        "run_ts",
    }
    try:
        result = get_unified_opportunities(
            user_id=user_id, region=region, limit=max(1, min(limit, 10)),
        )
        if not result.get("ok") or not result.get("opportunities"):
            return []

        from datetime import datetime as _dt, timezone as _tz
        now = _dt.now(_tz.utc)

        def _age_days(run_ts: Any) -> int | None:
            if not run_ts:
                return None
            try:
                if hasattr(run_ts, "tzinfo"):
                    dt = run_ts if run_ts.tzinfo else run_ts.replace(tzinfo=_tz.utc)
                else:
                    dt = _dt.fromisoformat(str(run_ts).replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=_tz.utc)
                return max(0, (now - dt).days)
            except Exception:
                return None

        out: list[dict[str, Any]] = []
        for opp in result["opportunities"][:limit]:
            item = {k: v for k, v in opp.items() if k in _KEEP and v is not None}
            # _build_idea_payload exposes the LA run timestamp as
            # `last_updated` (not `run_ts`); read both for safety.
            age = _age_days(opp.get("run_ts") or opp.get("last_updated"))
            if age is not None:
                item["verdict_age_days"] = age
                # Compact staleness label for the chat to surface inline
                if age <= 7:
                    item["verdict_freshness"] = "fresh"
                elif age <= 30:
                    item["verdict_freshness"] = "recent"
                else:
                    item["verdict_freshness"] = "stale"
            out.append(item)
        return out
    except Exception as exc:
        log.warning("get_compact_opportunities_for_context failed: %s", exc)
        return []


def _score_fit_component(c: dict[str, Any], portfolio: dict[str, Any]) -> float:
    """Portfolio fit as 0-1 value for display. Same logic as in _score_opportunity."""
    fit = 0.0
    sector = c.get("sector", "")
    held = c.get("held", False)
    if not held:
        fit += 0.15
        if sector in portfolio.get("missing_sectors", []):
            fit += 0.40
        elif sector in portfolio.get("underweight_sectors", []):
            fit += 0.25
        if portfolio.get("concentration_hhi", 0) > 1500 and sector not in portfolio.get("held_sectors", {}):
            fit += 0.20
    return _clamp(fit, 0.0, 1.0)
