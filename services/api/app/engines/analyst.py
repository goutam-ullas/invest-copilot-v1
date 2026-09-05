# app/engines/analyst.py
from __future__ import annotations

import json
import logging
import os
import re
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from openai import OpenAI
from sqlalchemy import text

from ..db import get_engine
from ..integrations import object_store
from ..migrations import has_table
from ..core.config import settings
from ..core.user_scope import normalize_user_id
from ..data import market_data
from .analyst_modules import config_store as analyst_config_store
from .analyst_modules import prepare_symbol_inputs, finalize_symbol_decision, analyze_narrative_and_facts
from .analyst_modules import classify_symbol_eligibility, assess_data_readiness
from .analyst_modules import persistence as analyst_persistence
from .coverage_manager import get_coverage_tier
from .insider_engine import fetch_insider_signals as _fetch_insider_signals
from .expectations import read_pref

log = logging.getLogger(__name__)
_FACTS_CANONICAL_AVAILABLE: bool | None = None

# -------------------------
# Tunables
# -------------------------
DEFAULT_TOP_N = int(os.getenv("ANALYST_DEFAULT_TOP_N", os.getenv("SCREENER_MAX_UNIVERSE_ROWS", "2500")))
DEFAULT_PROCESS_LIMIT = None  # analyze all screened rows by default
MAX_ANALYST_SYMBOLS = int(os.getenv("ANALYST_MAX_SYMBOLS", os.getenv("SCREENER_MAX_UNIVERSE_ROWS", "2500")))

MIN_EVIDENCE_DOCS = int(os.getenv("ANALYST_MIN_EVIDENCE_DOCS", "0"))
EVIDENCE_MAX_DOCS = int(os.getenv("ANALYST_EVIDENCE_MAX_DOCS", "8"))
EVIDENCE_EXCERPT_CHARS = int(os.getenv("ANALYST_EVIDENCE_EXCERPT_CHARS", "12000"))
ANALYST_EVIDENCE_DOC_TARGET_CHARS = int(os.getenv("ANALYST_EVIDENCE_DOC_TARGET_CHARS", str(max(12000, EVIDENCE_EXCERPT_CHARS))))
ANALYST_EVIDENCE_DOC_MAX_CHARS = int(os.getenv("ANALYST_EVIDENCE_DOC_MAX_CHARS", "20000"))
ANALYST_EVIDENCE_TOTAL_CHARS_BUDGET = int(os.getenv("ANALYST_EVIDENCE_TOTAL_CHARS_BUDGET", "100000"))
ANALYST_EVIDENCE_USE_OBJECT_STORE = os.getenv("ANALYST_EVIDENCE_USE_OBJECT_STORE", "1").lower() in ("1", "true", "yes")
COVERAGE_UNIVERSE_ENABLED = os.getenv("COVERAGE_UNIVERSE_ENABLED", "1").lower() in ("1", "true", "yes")

# Facts channel (company_facts)
ANALYST_FACTS_ENABLED = os.getenv("ANALYST_FACTS_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_FACTS_MAX_PERIODS = int(os.getenv("ANALYST_FACTS_MAX_PERIODS", "12"))  # last N periods per concept
ANALYST_FACTS_MIN_POINTS = int(os.getenv("ANALYST_FACTS_MIN_POINTS", "3"))  # need >=3 points for trend
ANALYST_FACTS_TARGET_UNIT = os.getenv("ANALYST_FACTS_TARGET_UNIT", "USD").strip() or "USD"
ANALYST_FACTS_REQUIRE_UNIT = os.getenv("ANALYST_FACTS_REQUIRE_UNIT", "0").lower() in ("1", "true", "yes")

# Optional concept allowlists (comma-separated). If empty, use defaults.
# These are concept *names* in company_facts.concept (e.g., Revenues, NetIncomeLoss).
_FACTS_REVENUE_CONCEPTS_ENV = (os.getenv("ANALYST_FACTS_REVENUE_CONCEPTS", "") or "").strip()
_FACTS_PROFIT_CONCEPTS_ENV = (os.getenv("ANALYST_FACTS_PROFIT_CONCEPTS", "") or "").strip()
_FACTS_FCF_CONCEPTS_ENV = (os.getenv("ANALYST_FACTS_FCF_CONCEPTS", "") or "").strip()

# Model
ANALYST_MODEL = os.getenv("ANALYST_MODEL", "") or getattr(settings, "ANALYST_MODEL", None) or "claude-opus-4-6"
ANALYST_DISABLE_LLM = os.getenv("ANALYST_DISABLE_LLM", "0").lower() in ("1", "true", "yes")
ANALYST_TIMEOUT_SECONDS = float(os.getenv("ANALYST_TIMEOUT_SECONDS", "90"))
ANALYST_COVERAGE_AWARE = os.getenv("ANALYST_COVERAGE_AWARE", "1").lower() in ("1", "true", "yes")
ETF_VERDICT_IN_ANALYST = os.getenv("ETF_VERDICT_IN_ANALYST", "1").lower() in ("1", "true", "yes")
ANALYST_INSIDER_ENABLED = os.getenv("ANALYST_INSIDER_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_OPTIONS_FLOW_ENABLED = os.getenv("ANALYST_OPTIONS_FLOW_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_OPTIONS_FLOW_SENTIMENT_ENABLED = os.getenv("ANALYST_OPTIONS_FLOW_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_NEWS_SENTIMENT_ENABLED = os.getenv("ANALYST_NEWS_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")

SOURCES_USED_DEFAULT = "company_docs+company_facts+llm+market_price"

PRICE_STALE_HOURS = int(os.getenv("ANALYST_PRICE_STALE_HOURS", "48"))
HYBRID_QUOTE_STALE_HOURS = int(os.getenv("HYBRID_QUOTE_STALE_HOURS", "96"))
TARGET_RANGE_ENABLED = os.getenv("ANALYST_TARGET_RANGE_ENABLED", "1").lower() in ("1", "true", "yes")
TARGET_GATE_MAX_DISPERSION = float(os.getenv("ANALYST_TARGET_GATE_MAX_DISPERSION", "1.0"))
TARGET_GATE_MIN_ANCHORS = int(os.getenv("ANALYST_TARGET_GATE_MIN_ANCHORS", "2"))
TARGET_GATE_MIN_SINGLE_ANCHOR_CONF = float(os.getenv("ANALYST_TARGET_GATE_MIN_SINGLE_ANCHOR_CONF", "0.6"))
TARGET_UNCERTAINTY_REASONS = {"high_anchor_disagreement", "insufficient_anchors", "implied_move_exceeds_vol_cap"}
ANALYST_VIEW_THRESHOLDS_V2 = os.getenv("ANALYST_VIEW_THRESHOLDS_V2", "1").lower() in ("1", "true", "yes")
TARGET_DCF_YEARS = int(os.getenv("ANALYST_TARGET_DCF_YEARS", "5"))
TARGET_DCF_MIN_GROWTH = float(os.getenv("ANALYST_TARGET_DCF_MIN_GROWTH", "-0.03"))
TARGET_DCF_MAX_GROWTH = float(os.getenv("ANALYST_TARGET_DCF_MAX_GROWTH", "0.10"))
TARGET_DCF_BASE_RF = float(os.getenv("ANALYST_TARGET_DCF_BASE_RF", "0.042"))
TARGET_DCF_BASE_ERP = float(os.getenv("ANALYST_TARGET_DCF_BASE_ERP", "0.055"))
TARGET_DCF_TG_MIN = float(os.getenv("ANALYST_TARGET_DCF_TG_MIN", "0.01"))
TARGET_DCF_TG_MAX = float(os.getenv("ANALYST_TARGET_DCF_TG_MAX", "0.03"))
DISCLOSURE_TEXT = "Not investment advice. For informational purposes only."
COMPOSITE_W_QUALITY = float(os.getenv("ANALYST_COMPOSITE_W_QUALITY", "0.50"))
COMPOSITE_W_VALUATION = float(os.getenv("ANALYST_COMPOSITE_W_VALUATION", "0.30"))
COMPOSITE_W_RISK = float(os.getenv("ANALYST_COMPOSITE_W_RISK", "0.20"))
ANALYST_ELIGIBILITY_MIN_MARKET_CAP = float(os.getenv("ANALYST_ELIGIBILITY_MIN_MARKET_CAP", "500000000"))
ANALYST_ELIGIBILITY_MIN_PRICE = float(os.getenv("ANALYST_ELIGIBILITY_MIN_PRICE", "5"))
ANALYST_ELIGIBILITY_MIN_DOLLAR_VOL_90D = float(os.getenv("ANALYST_ELIGIBILITY_MIN_DOLLAR_VOL_90D", "5000000"))
ANALYST_READY_MIN_EVIDENCE_DOCS = int(os.getenv("ANALYST_READY_MIN_EVIDENCE_DOCS", "0"))
ANALYST_READY_MIN_REVENUE_POINTS = int(os.getenv("ANALYST_READY_MIN_REVENUE_POINTS", "0"))
ANALYST_READY_MIN_PROFIT_POINTS = int(os.getenv("ANALYST_READY_MIN_PROFIT_POINTS", "0"))
ANALYST_READY_MIN_FCF_POINTS = int(os.getenv("ANALYST_READY_MIN_FCF_POINTS", "0"))
ANALYST_READY_MIN_FUNDAMENTALS_POINTS = int(os.getenv("ANALYST_READY_MIN_FUNDAMENTALS_POINTS", "0"))
ANALYST_READY_MIN_FACT_SERIES_PASS = int(os.getenv("ANALYST_READY_MIN_FACT_SERIES_PASS", "0"))
ANALYST_READY_REQUIRE_ALL_FACT_SERIES = os.getenv("ANALYST_READY_REQUIRE_ALL_FACT_SERIES", "0").lower() in ("1", "true", "yes")
ANALYST_READY_MIN_HISTORY_POINTS = int(os.getenv("ANALYST_READY_MIN_HISTORY_POINTS", "0"))
ANALYST_READY_ALLOW_QUOTE_ONLY_PRICE = os.getenv("ANALYST_READY_ALLOW_QUOTE_ONLY_PRICE", "1").lower() in ("1", "true", "yes")
ANALYST_READY_REQUIRE_PRICE_SANITY_OK = os.getenv("ANALYST_READY_REQUIRE_PRICE_SANITY_OK", "0").lower() in ("1", "true", "yes")
ANALYST_READY_REQUIRE_TARGET_RANGE = os.getenv("ANALYST_READY_REQUIRE_TARGET_RANGE", "0").lower() in ("1", "true", "yes")
ANALYST_TARGET_ALLOW_FALLBACK = os.getenv("ANALYST_TARGET_ALLOW_FALLBACK", "1").lower() in ("1", "true", "yes")
ANALYST_CONSENSUS_ENABLED = os.getenv("ANALYST_CONSENSUS_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_FORENSIC_ENABLED = os.getenv("ANALYST_FORENSIC_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_COMPS_ENABLED = os.getenv("ANALYST_COMPS_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_USE_FORWARD_MODEL = os.getenv("ANALYST_USE_FORWARD_MODEL", "1").lower() in ("1", "true", "yes")
ANALYST_THESIS_ENABLED = os.getenv("ANALYST_THESIS_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_FILING_SENTIMENT_ENABLED = os.getenv("ANALYST_FILING_SENTIMENT_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_CATALYST_ENABLED = os.getenv("ANALYST_CATALYST_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_KNOWLEDGE_BASE_ENABLED = os.getenv("ANALYST_KNOWLEDGE_BASE_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_CONVICTION_V2_ENABLED = os.getenv("ANALYST_CONVICTION_V2_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_BALANCE_SHEET_V2_ENABLED = os.getenv("ANALYST_BALANCE_SHEET_V2_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_EARNINGS_CONTEXT_ENABLED = os.getenv("ANALYST_EARNINGS_CONTEXT_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_FACTOR_SCORES_ENABLED = os.getenv("ANALYST_FACTOR_SCORES_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_QUANT_FALLBACK_ENABLED = os.getenv("ANALYST_QUANT_FALLBACK_ENABLED", "1").lower() in ("1", "true", "yes")
ANALYST_QUANT_BLEND_WEIGHT = float(os.getenv("ANALYST_QUANT_BLEND_WEIGHT", "0.35"))
# Legacy debate flag retired 2026-05-17. Lead Analyst is the sole production
# path; left as a constant for any caller still importing the name.
ANALYST_ADVERSARIAL_DEBATE = True
IDEAS_LOOKBACK_DAYS = int(os.getenv("IDEAS_LOOKBACK_DAYS", "14"))


def _facts_canonical_available() -> bool:
    global _FACTS_CANONICAL_AVAILABLE
    if _FACTS_CANONICAL_AVAILABLE is not None:
        return _FACTS_CANONICAL_AVAILABLE
    try:
        _FACTS_CANONICAL_AVAILABLE = bool(has_table("company_facts_canonical"))
    except Exception:
        _FACTS_CANONICAL_AVAILABLE = False
    return _FACTS_CANONICAL_AVAILABLE

# Sector-aware method policy for valuation anchors.
_ALL_VALUATION_METHODS = {
    "sector_pe",
    "sector_ps",
    "sector_ev_ebitda_proxy",
    "earnings_yield",
    "fcf_yield",
    "dcf_lite",
    "peer_regression",
}
_ALLOWED_VALUATION_METHODOLOGIES = {"blended", "multiples", "cash_flow", "yield", "conservative"}

# Evidence doc-type priority (annual > quarterly > other)
DOC_TYPE_PRIORITY = {
    "10-K": 1,
    "20-F": 1,
    "10-Q": 2,
    "6-K": 3,
    "8-K": 4,
}

# -------------------------
# Config persistence (DB)
# -------------------------
def _ensure_analyst_config_table() -> None:
    analyst_config_store.ensure_table()


def _default_analyst_config() -> dict[str, Any]:
    return {
        "min_evidence_docs": int(MIN_EVIDENCE_DOCS),
        "evidence_max_docs": int(EVIDENCE_MAX_DOCS),
        "evidence_excerpt_chars": int(EVIDENCE_EXCERPT_CHARS),
        "facts_enabled": bool(ANALYST_FACTS_ENABLED),
        "facts_max_periods": int(ANALYST_FACTS_MAX_PERIODS),
        "facts_min_points": int(ANALYST_FACTS_MIN_POINTS),
        "facts_target_unit": ANALYST_FACTS_TARGET_UNIT,
        "facts_require_unit": bool(ANALYST_FACTS_REQUIRE_UNIT),
        "llm_disabled": bool(ANALYST_DISABLE_LLM),
    }


def get_analyst_config_db(user_id: str | None = None) -> dict[str, Any]:
    _ensure_analyst_config_table()
    uid = normalize_user_id(user_id)
    row = _get_analyst_config_row(uid)
    if not row:
        defaults = _default_analyst_config()
        _insert_analyst_config(defaults, uid)
        return defaults
    data = dict(row)
    defaults = _default_analyst_config()
    defaults.update({k: v for k, v in data.items() if v is not None})
    return defaults


def set_analyst_config_db(incoming: dict[str, Any], user_id: str | None = None) -> dict[str, Any]:
    _ensure_analyst_config_table()
    uid = normalize_user_id(user_id)
    current_row = _get_analyst_config_row(uid)
    current = _default_analyst_config()
    if current_row:
        current.update({k: v for k, v in dict(current_row).items() if v is not None})
    merged = {**current, **{k: v for k, v in incoming.items() if v is not None}}
    return analyst_config_store.upsert(merged, uid)


def _get_analyst_config_row(user_id: str | None = None) -> Optional[dict[str, Any]]:
    return analyst_config_store.get_row(user_id)


def _insert_analyst_config(values: dict[str, Any], user_id: str | None = None) -> None:
    analyst_config_store.insert_default(values, user_id)


def _apply_runtime_config(cfg: dict[str, Any]) -> None:
    global MIN_EVIDENCE_DOCS
    global EVIDENCE_MAX_DOCS
    global EVIDENCE_EXCERPT_CHARS
    global ANALYST_FACTS_ENABLED
    global ANALYST_FACTS_MAX_PERIODS
    global ANALYST_FACTS_MIN_POINTS
    global ANALYST_FACTS_TARGET_UNIT
    global ANALYST_FACTS_REQUIRE_UNIT
    global ANALYST_DISABLE_LLM

    MIN_EVIDENCE_DOCS = int(cfg.get("min_evidence_docs", MIN_EVIDENCE_DOCS))
    EVIDENCE_MAX_DOCS = int(cfg.get("evidence_max_docs", EVIDENCE_MAX_DOCS))
    EVIDENCE_EXCERPT_CHARS = int(cfg.get("evidence_excerpt_chars", EVIDENCE_EXCERPT_CHARS))
    ANALYST_FACTS_ENABLED = bool(cfg.get("facts_enabled", ANALYST_FACTS_ENABLED))
    ANALYST_FACTS_MAX_PERIODS = int(cfg.get("facts_max_periods", ANALYST_FACTS_MAX_PERIODS))
    ANALYST_FACTS_MIN_POINTS = int(cfg.get("facts_min_points", ANALYST_FACTS_MIN_POINTS))
    ANALYST_FACTS_TARGET_UNIT = str(cfg.get("facts_target_unit", ANALYST_FACTS_TARGET_UNIT))
    ANALYST_FACTS_REQUIRE_UNIT = bool(cfg.get("facts_require_unit", ANALYST_FACTS_REQUIRE_UNIT))
    ANALYST_DISABLE_LLM = bool(cfg.get("llm_disabled", ANALYST_DISABLE_LLM))

# -------------------------
# Helpers
# -------------------------
def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _table_has_column(table: str, column: str) -> bool:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema='public'
                  AND table_name=:t
                  AND column_name=:c
                LIMIT 1
                """
            ),
            {"t": table, "c": column},
        ).first()
    return bool(row)


def _ensure_analyst_region_columns() -> None:
    with get_engine().begin() as conn:
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS region TEXT"))
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS region TEXT"))
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS user_id TEXT"))
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS user_id TEXT"))
        conn.execute(
            text("UPDATE analyst_rankings SET region = :region WHERE region IS NULL OR region = ''"),
            {"region": "us"},
        )
        conn.execute(
            text("UPDATE analyst_research SET region = :region WHERE region IS NULL OR region = ''"),
            {"region": "us"},
        )
        conn.execute(
            text("UPDATE analyst_rankings SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )
        conn.execute(
            text("UPDATE analyst_research SET user_id = :user_id WHERE user_id IS NULL OR user_id = ''"),
            {"user_id": normalize_user_id(None)},
        )


def _ensure_analyst_output_columns() -> None:
    with get_engine().begin() as conn:
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS price_snapshot JSONB"))
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS target_range JSONB"))
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS upside_pct DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE analyst_research ADD COLUMN IF NOT EXISTS why_now TEXT"))
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS price_snapshot JSONB"))
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS target_range JSONB"))
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS upside_pct DOUBLE PRECISION"))
        conn.execute(text("ALTER TABLE analyst_rankings ADD COLUMN IF NOT EXISTS why_now TEXT"))


def _ensure_market_prices_table() -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS market_prices (
                  symbol TEXT NOT NULL,
                  asof_ts TIMESTAMPTZ NOT NULL,
                  price DOUBLE PRECISION,
                  currency TEXT,
                  source TEXT,
                  region TEXT,
                  PRIMARY KEY (symbol, asof_ts)
                )
                """
            )
        )


def _store_price_history(
    *,
    symbol: str,
    history: list[dict[str, Any]],
    currency: str | None,
    source: str,
    region: str | None,
) -> None:
    if not history:
        return
    _ensure_market_prices_table()
    payload: list[dict[str, Any]] = []
    for row in history:
        ts = row.get("ts")
        px = row.get("close")
        if not ts or px is None:
            continue
        payload.append(
            {
                "symbol": symbol,
                "asof_ts": ts,
                "price": float(px),
                "currency": currency,
                "source": source,
                "region": region,
            }
        )
    if not payload:
        return
    with get_engine().begin() as conn:
        for p in payload:
            conn.execute(
                text(
                    """
                    INSERT INTO market_prices (symbol, asof_ts, price, currency, source, region)
                    VALUES (:symbol, CAST(:asof_ts AS timestamptz), :price, :currency, :source, :region)
                    ON CONFLICT (symbol, asof_ts) DO UPDATE SET
                      price = EXCLUDED.price,
                      currency = EXCLUDED.currency,
                      source = EXCLUDED.source,
                      region = EXCLUDED.region
                    """
                ),
                p,
            )


def _safe_float(x: Any) -> float | None:
    try:
        if x is None:
            return None
        if isinstance(x, Decimal):
            return float(x)
        return float(x)
    except Exception:
        return None


def _median(vals: list[float]) -> float | None:
    xs = sorted([float(x) for x in vals if x is not None])
    if not xs:
        return None
    n = len(xs)
    mid = n // 2
    if n % 2 == 1:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def _winsorize(vals: list[float], lower_q: float = 0.1, upper_q: float = 0.9) -> list[float]:
    xs = sorted([float(v) for v in vals if v is not None and not math.isnan(float(v)) and not math.isinf(float(v))])
    if not xs:
        return []
    if len(xs) < 5:
        return xs
    lower_idx = int((len(xs) - 1) * lower_q)
    upper_idx = int((len(xs) - 1) * upper_q)
    lo = xs[max(0, min(lower_idx, len(xs) - 1))]
    hi = xs[max(0, min(upper_idx, len(xs) - 1))]
    return [_clamp(x, lo, hi) for x in xs]


def _json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, tuple):
        return [_json_safe(v) for v in obj]
    return obj


def _valid_quote(q: str) -> bool:
    q = (q or "").strip()
    if len(q) < 20:
        return False
    if q.count(" ") < 4:
        return False
    if ":" in q and q.count(" ") < 8:
        return False
    return True


def _filter_quotes(quotes: Any) -> list[dict[str, Any]]:
    if not isinstance(quotes, list):
        return []
    out: list[dict[str, Any]] = []
    for x in quotes:
        if not isinstance(x, dict):
            continue
        q = x.get("quote") or ""
        if _valid_quote(q):
            out.append(x)
    return out


def _validate_quotes_against_evidence(llm_out: dict[str, Any], evidence: list[dict[str, Any]]) -> None:
    """Remove unverifiable quotes and enforce data_point_count → confidence cap (in-place)."""
    # Quote fingerprint validation
    quotes = llm_out.get("quotes")
    if isinstance(quotes, list) and evidence:
        all_text = " ".join((e.get("content") or "") for e in evidence).lower()
        validated: list[Any] = []
        for q in quotes:
            if not isinstance(q, dict):
                continue
            text = str(q.get("quote") or "").strip()
            if not text:
                continue
            # Fingerprint: first 6 content words (skip leading punctuation/articles)
            words = [w for w in text.split() if len(w) > 2][:6]
            fingerprint = " ".join(words).lower()
            if len(fingerprint) < 10 or fingerprint in all_text:
                validated.append(q)
        llm_out["quotes"] = validated

    # Enforce: data_point_count < 2 → confidence ≤ 0.50
    signals = llm_out.get("signals")
    if isinstance(signals, dict):
        for sig_key, sig_val in signals.items():
            if not isinstance(sig_val, dict):
                continue
            dpc = sig_val.get("data_point_count")
            try:
                dpc_int = int(dpc) if dpc is not None else None
            except (TypeError, ValueError):
                dpc_int = None
            if dpc_int is not None and dpc_int < 2:
                conf = sig_val.get("confidence")
                try:
                    conf_f = float(conf) if conf is not None else 0.50
                except (TypeError, ValueError):
                    conf_f = 0.50
                if conf_f > 0.50:
                    sig_val["confidence"] = 0.50  # enforce cap in-place


_TRIGGER_PATTERN = re.compile(
    r"(?:if|when)\s+.{5,}.+(?:\$[\d,.]+|[\d,.]+%|eps|revenue|margin|ebitda|ratio|guidance|sales|income|cash)",
    re.IGNORECASE,
)
_TRIGGER_IMPACT_PATTERN = re.compile(
    r"(?:\$[\d,.]+|\+[\d.]+%|-[\d.]+%|[\d.]+%\s*(?:upside|downside)|re-rates?|likely\s+(?:reach|drop|fall|rise|trade))",
    re.IGNORECASE,
)


def _validate_llm_triggers(llm_out: dict[str, Any]) -> list[str]:
    """Enforce bull/bear trigger format: must reference metric + value + price impact.

    Returns list of post_processing_flags describing any replacements made.
    """
    flags: list[str] = []
    for key, fallback in (
        ("bull_case_trigger", "No specific bull trigger identified from available evidence."),
        ("bear_case_trigger", "No specific bear trigger identified from available evidence."),
    ):
        trigger = llm_out.get(key)
        if not isinstance(trigger, str) or not trigger.strip():
            llm_out[key] = fallback
            flags.append(f"{key}_missing_replaced")
            continue
        t = trigger.strip()
        has_metric = bool(_TRIGGER_PATTERN.search(t))
        has_impact = bool(_TRIGGER_IMPACT_PATTERN.search(t))
        if not has_metric or not has_impact:
            log.debug("trigger_format_fail key=%s trigger=%r", key, t[:120])
            llm_out[key] = fallback
            flags.append(f"{key}_vague_replaced")
    return flags


def _sanitize_pg_text(s: str | None) -> str | None:
    if s is None:
        return None
    return s.replace("\x00", "")


def _sanitize_obj(obj: Any) -> Any:
    if obj is None:
        return None
    if isinstance(obj, str):
        return _sanitize_pg_text(obj)
    if isinstance(obj, list):
        return [_sanitize_obj(x) for x in obj]
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            kk = _sanitize_pg_text(k) if isinstance(k, str) else k
            out[kk] = _sanitize_obj(v)
        return out
    return obj


def _latest_screener_run_ts(region: str | None = None, user_id: str | None = None) -> Optional[datetime]:
    has_region = _table_has_column("screen_results", "region")
    has_user = _table_has_column("screen_results", "user_id")
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) FROM screen_results"
        params: dict[str, Any] = {}
        # score_total IS NOT NULL → comprehensive FACTOR run, never a
        # _quick_profile_enrich stub (profile rows have NULL factor scores
        # but a fresh run_ts that would otherwise win MAX()).
        where: list[str] = ["score_total IS NOT NULL"]
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = normalize_user_id(user_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        return conn.execute(text(sql), params).scalar()


def _fetch_screen_universe(
    screener_run_ts: datetime,
    limit: int | None = None,
    region: str | None = None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    optional_cols: list[str] = []
    if _table_has_column("screen_results", "universe_run_ts"):
        optional_cols.append("universe_run_ts")
    if _table_has_column("screen_results", "country"):
        optional_cols.append("country")
    if _table_has_column("screen_results", "industry"):
        optional_cols.append("industry")
    if _table_has_column("screen_results", "price"):
        optional_cols.append("price")
    if _table_has_column("screen_results", "dollar_vol_90d"):
        optional_cols.append("dollar_vol_90d")
    if _table_has_column("screen_results", "mom_12m"):
        optional_cols.append("mom_12m")
    if _table_has_column("screen_results", "score_momentum"):
        optional_cols.append("score_momentum")
    if _table_has_column("screen_results", "score_sector_neutral_mom"):
        optional_cols.append("score_sector_neutral_mom")
    optional_sql = (", " + ", ".join(optional_cols)) if optional_cols else ""
    sql = f"""
      SELECT symbol, name, sector, risk_band, score_total,
             market_cap, currency, pe_fwd, ps_fwd, ev_ebitda,
             net_debt_ebitda, vol_1y{optional_sql}
      FROM screen_results
      WHERE symbol IS NOT NULL AND symbol <> ''
      ORDER BY score_total DESC NULLS LAST
    """
    where: list[str] = ["run_ts = :rt"]
    if region and _table_has_column("screen_results", "region"):
        where.append("region = :region")
    if _table_has_column("screen_results", "user_id"):
        where.append("user_id = :user_id")
    sql = sql.replace("WHERE symbol IS NOT NULL AND symbol <> ''", f"WHERE {' AND '.join(where)} AND symbol IS NOT NULL AND symbol <> ''")
    params: dict[str, Any] = {
        "rt": screener_run_ts,
        "lim": int(limit) if limit else None,
        "region": region,
        "user_id": normalize_user_id(user_id),
    }
    if limit:
        sql += " LIMIT :lim"
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(sql),
            params,
        ).mappings().all()
    return [dict(r) for r in rows]


def _enrich_universe_multiples(universe: list[dict[str, Any]]) -> None:
    """Batch-enrich universe with forward multiples from consensus_estimates (FMP).

    Computes pe_fwd = price / next-year EPS from consensus_estimates table.
    No external API calls — pure DB lookup, instant.
    """
    try:
        eng = get_engine()
        with eng.connect() as conn:
            # Get nearest forward EPS for all symbols in one query
            syms = [r.get("symbol", "") for r in universe if r.get("symbol")]
            if not syms:
                return
            # NTM EPS (nearest forward period)
            rows = conn.execute(text("""
                SELECT DISTINCT ON (symbol)
                    symbol, eps_est_mean, rev_est_mean
                FROM consensus_estimates
                WHERE eps_est_mean IS NOT NULL AND eps_est_mean > 0
                ORDER BY symbol, period_end ASC
            """)).fetchall()
            est_map = {r[0]: {"eps": r[1], "rev": r[2]} for r in rows}

            # Full 5-year EPS trajectory for consensus DCF
            traj_rows = conn.execute(text("""
                SELECT symbol, period_end, eps_est_mean
                FROM consensus_estimates
                WHERE eps_est_mean IS NOT NULL AND eps_est_mean > 0
                ORDER BY symbol, period_end ASC
            """)).fetchall()
            traj_map: dict[str, list[tuple[str, float]]] = {}
            for r in traj_rows:
                sym_t = r[0]
                if sym_t not in traj_map:
                    traj_map[sym_t] = []
                traj_map[sym_t].append((str(r[1]), r[2]))

        enriched = 0
        for row in universe:
            sym = row.get("symbol", "")
            pe = _safe_float(row.get("pe_fwd"))
            if pe:
                continue
            est = est_map.get(sym)
            if not est:
                continue
            price = _safe_float(row.get("price"))
            mktcap = _safe_float(row.get("market_cap"))
            eps = _safe_float(est.get("eps"))
            rev = _safe_float(est.get("rev"))
            if eps and eps > 0 and price and price > 0:
                row["pe_fwd"] = price / eps
                enriched += 1
            if rev and rev > 0 and mktcap and mktcap > 0 and not _safe_float(row.get("ps_fwd")):
                row["ps_fwd"] = mktcap / rev
            # Attach full EPS trajectory for consensus DCF
            traj = traj_map.get(sym)
            if traj and len(traj) >= 2:
                row["consensus_eps_trajectory"] = traj
                # Also compute forward EPS growth rate (NTM → NTM+1)
                if len(traj) >= 2 and traj[0][1] > 0:
                    row["fwd_eps_growth"] = (traj[1][1] / traj[0][1]) - 1.0

        if enriched:
            log.info("enriched %d/%d universe with FMP consensus (pe_fwd)", enriched, len(universe))
    except Exception as e:
        log.warning("_enrich_universe_multiples failed: %s", e)


def _compute_group_medians(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    """Compute valuation medians for a group of comparable rows."""
    pe_vals = [v for v in (_safe_float(r.get("pe_fwd")) for r in rows) if v and v > 0]
    ps_vals = [v for v in (_safe_float(r.get("ps_fwd")) for r in rows) if v and v > 0]
    ev_vals = [v for v in (_safe_float(r.get("ev_ebitda")) for r in rows) if v and v > 0]
    earnings_yields = [1.0 / v for v in pe_vals if v > 0]
    cagr_vals = [v for v in (_safe_float(r.get("rev_cagr_3y")) for r in rows) if v is not None]
    return {
        "pe_fwd": _median(_winsorize(pe_vals)),
        "ps_fwd": _median(_winsorize(ps_vals)),
        "ev_ebitda": _median(_winsorize(ev_vals)),
        "earnings_yield": _median(_winsorize(earnings_yields)),
        "fcf_yield": None,
        "median_rev_cagr_3y": _median(cagr_vals) if cagr_vals else None,
        "peer_count": len(pe_vals),
    }


MIN_INDUSTRY_PEERS = int(os.getenv("ANALYST_MIN_INDUSTRY_PEERS", "3"))


def _compute_sector_medians(universe: list[dict[str, Any]]) -> dict[str, dict[str, float | None]]:
    """Compute valuation medians at industry level (preferred) with sector fallback.

    Returns a dict keyed by BOTH industry name and sector name.
    Industry-level medians are more accurate (MSFT compared to software peers,
    not all tech). When an industry has fewer than MIN_INDUSTRY_PEERS symbols
    with data, we fall back to the broader sector median.
    """
    # Group by industry (granular)
    industry_groups: dict[str, list[dict[str, Any]]] = {}
    sector_groups: dict[str, list[dict[str, Any]]] = {}
    for r in universe:
        industry = (r.get("industry") or "").strip()
        sector = (r.get("sector") or "Unknown").strip() or "Unknown"
        if industry:
            industry_groups.setdefault(industry, []).append(r)
        sector_groups.setdefault(sector, []).append(r)

    medians: dict[str, dict[str, float | None]] = {}

    # Compute sector-level medians (broad fallback)
    for sector, rows in sector_groups.items():
        medians[sector] = _compute_group_medians(rows)

    # Compute industry-level medians (precise, preferred)
    # Only use if enough peers have data
    for industry, rows in industry_groups.items():
        ind_medians = _compute_group_medians(rows)
        if (ind_medians.get("peer_count") or 0) >= MIN_INDUSTRY_PEERS:
            medians[industry] = ind_medians
        # else: industry too small, symbol will fall back to sector key

    log.info(
        "peer medians: %d industries (>=%d peers) + %d sectors",
        sum(1 for k, v in medians.items() if k in industry_groups and (v.get("peer_count") or 0) >= MIN_INDUSTRY_PEERS),
        MIN_INDUSTRY_PEERS,
        len(sector_groups),
    )
    return medians


def _classify_earnings_quality(eq: dict | None) -> dict:
    """Classify beat_rate + trend into an improving/flat/deteriorating signal."""
    if not eq or int(eq.get("quarters_analyzed") or 0) < 2:
        return {"label": "unknown", "confidence": 0.0}
    br = float(eq.get("beat_rate") or 0)
    trend = str(eq.get("trend") or "stable")
    magnitude_trend = str(eq.get("magnitude_trend") or "stable")
    if br >= 0.75 and trend != "deteriorating":
        label, conf = "improving", 0.75
    elif br < 0.50 or trend == "deteriorating":
        label, conf = "deteriorating", 0.70
    else:
        label, conf = "flat", 0.55
    # Upgrade to strongly_improving when surprise margins are also expanding
    if label == "improving" and magnitude_trend == "expanding":
        label = "strongly_improving"
        conf = min(conf + 0.10, 0.90)
    return {
        "label": label,
        "confidence": conf,
        "beat_rate": br,
        "last_surprise_pct": eq.get("last_surprise_pct"),
        "magnitude_trend": magnitude_trend,
    }


def _classify_beat_acceleration(eq: dict | None) -> dict:
    """Classify surprise-magnitude acceleration: recent 2Q avg vs prior 2Q avg."""
    if not eq or eq.get("beat_acceleration_pct") is None:
        return {"label": "unknown", "confidence": 0.0}
    acc = float(eq["beat_acceleration_pct"])
    if acc >= 1.5:
        label, conf = "accelerating", 0.70
    elif acc >= 0.5:
        label, conf = "mild_acceleration", 0.55
    elif acc <= -1.5:
        label, conf = "decelerating", 0.70
    elif acc <= -0.5:
        label, conf = "mild_deceleration", 0.55
    else:
        label, conf = "stable", 0.50
    return {"label": label, "confidence": conf, "beat_acceleration_pct": acc}


def _classify_price_momentum(price_signals: dict | None) -> dict:
    """Classify 3-month price momentum into a directional signal."""
    if not price_signals:
        return {"label": "unknown", "confidence": 0.0}
    mom3m = _safe_float(price_signals.get("price_momentum_3m"))
    drawdown = _safe_float(price_signals.get("drawdown_from_52w_high"))
    if mom3m is None:
        return {"label": "unknown", "confidence": 0.0}
    if mom3m > 0.15:
        label, conf = "strong", 0.65
    elif mom3m > 0.05:
        label, conf = "positive", 0.60
    elif mom3m >= -0.10:
        label, conf = "neutral", 0.50
    elif mom3m >= -0.20:
        label, conf = "weak", 0.60
    else:
        label, conf = "negative", 0.65
    # Boost confidence if deep drawdown confirms weakness
    if drawdown is not None and drawdown < -0.35 and label in ("weak", "negative"):
        conf = min(conf + 0.05, 0.85)
    return {
        "label": label,
        "confidence": conf,
        "mom_3m_pct": round(mom3m * 100, 1),
        "ma_cross": str(price_signals.get("ma_cross") or "neutral") if price_signals else "neutral",
        "rsi_14": price_signals.get("rsi_14") if price_signals else None,
    }


def _classify_forward_estimates(fe: dict | None) -> dict:
    """Classify forward EPS growth into a signal label."""
    if not fe or fe.get("fwd_growth_pct") is None:
        return {"label": "unknown", "confidence": 0.0}
    pct = float(fe.get("fwd_growth_pct") or 0)
    analysts = int(fe.get("num_analysts") or 0)
    conf = 0.70 if analysts >= 3 else 0.50
    if pct > 15:
        label = "strong_growth"
    elif pct > 5:
        label = "moderate_growth"
    elif pct >= -5:
        label = "flat"
    else:
        label = "declining"
    return {"label": label, "confidence": conf, "fwd_growth_pct": pct, "num_analysts": analysts}


def _classify_short_interest(si: dict | None) -> dict:
    """Pass-through classifier for short interest signal from market_data."""
    if not si or not si.get("label"):
        return {"label": "neutral", "confidence": 0.0}
    return {
        "label": str(si.get("label") or "neutral"),
        "confidence": float(si.get("confidence") or 0.0),
        "short_pct": si.get("short_pct"),
        "trend": si.get("trend"),
    }


def _classify_upgrade_downgrade(ud: dict | None) -> dict:
    """Classify net analyst upgrade/downgrade score into a directional signal."""
    if not ud:
        return {"label": "neutral", "confidence": 0.0}
    net = int(ud.get("net_score") or 0)
    if net >= 3:
        label, conf = "strong_positive", 0.80
    elif net >= 1:
        label, conf = "positive", 0.70
    elif net == 0:
        label, conf = "neutral", 0.55
    elif net >= -2:
        label, conf = "negative", 0.70
    else:
        label, conf = "strong_negative", 0.80
    return {"label": label, "confidence": conf, "net_score": net,
            "upgrades": ud.get("upgrades", 0), "downgrades": ud.get("downgrades", 0)}


def _classify_news_sentiment(ns: dict | None) -> dict:
    """Pass-through classifier for Polygon news sentiment signal."""
    if not ns or not ns.get("label"):
        return {"label": "neutral", "confidence": 0.0}
    return {
        "label": str(ns.get("label") or "neutral"),
        "confidence": float(ns.get("confidence") or 0.0),
        "pos_score": ns.get("pos_score"),
        "neg_score": ns.get("neg_score"),
        "articles_with_sentiment": ns.get("articles_with_sentiment"),
    }


def _classify_options_flow(of: dict | None) -> dict:
    """Pass-through classifier for Polygon unusual options flow signal."""
    if not of or not of.get("label"):
        return {"label": "neutral", "confidence": 0.0}
    return {
        "label": str(of.get("label") or "neutral"),
        "confidence": float(of.get("confidence") or 0.0),
        "call_unusual_prem_usd": of.get("call_unusual_prem_usd"),
        "put_unusual_prem_usd": of.get("put_unusual_prem_usd"),
        "unusual_contract_count": of.get("unusual_contract_count"),
        "put_call_volume_ratio": of.get("put_call_volume_ratio"),
    }


def _classify_options_flow_sentiment(s: dict | None) -> dict:
    """Pass-through classifier for the graded options-flow sentiment signal."""
    if not s or not s.get("label"):
        return {"label": "neutral", "score": 0.0, "confidence": 0.0}
    return {
        "label": str(s.get("label") or "neutral"),
        "score": float(s.get("score") or 0.0),
        "confidence": float(s.get("confidence") or 0.0),
        "put_call_volume_ratio": s.get("put_call_volume_ratio"),
        "net_premium_score": s.get("net_premium_score"),
        "unusual_contract_count": s.get("unusual_contract_count"),
        "data_quality": s.get("data_quality"),
    }


def _classify_sector_momentum(sm: dict | None) -> dict:
    """Pass-through classifier for sector-relative momentum signal."""
    if not sm or not sm.get("label"):
        return {"label": "unknown", "confidence": 0.0}
    return {
        "label": str(sm.get("label") or "unknown"),
        "confidence": float(sm.get("confidence") or 0.0),
        "relative_mom_pct": sm.get("relative_mom_pct"),
        "sector_etf": sm.get("sector_etf"),
    }


def _classify_sell_side_consensus(consensus: dict | None) -> dict:
    """Map sell-side consensus rating to a scored signal.

    Ratings from Finnhub recommendation: STRONG_BUY, BUY, HOLD, SELL, STRONG_SELL.
    Treated as a confirmation signal: agreement with model view boosts conviction;
    disagreement flags a conflict.
    """
    if not consensus or not isinstance(consensus, dict):
        return {"label": "unavailable", "confidence": 0.0}
    rating = str(consensus.get("rating") or "").strip().upper()
    if not rating:
        return {"label": "unavailable", "confidence": 0.0}
    if rating in ("STRONG_BUY",):
        label, conf = "strong_buy", 0.75
    elif rating in ("BUY",):
        label, conf = "buy", 0.65
    elif rating in ("HOLD",):
        label, conf = "hold", 0.50
    elif rating in ("SELL",):
        label, conf = "sell", 0.65
    elif rating in ("STRONG_SELL",):
        label, conf = "strong_sell", 0.75
    else:
        return {"label": "unavailable", "confidence": 0.0}
    counts = consensus.get("counts") or {}
    total = sum(v for v in counts.values() if isinstance(v, (int, float)) and v is not None)
    return {"label": label, "confidence": conf, "rating": rating, "total_analysts": int(total)}


def _compute_competitive_growth(screen_row: dict, sector_median: dict) -> dict:
    """Compare stock revenue CAGR vs sector median to label competitive position."""
    stock_cagr = _safe_float(screen_row.get("rev_cagr_3y"))
    median_cagr = _safe_float(sector_median.get("median_rev_cagr_3y"))
    if stock_cagr is None or median_cagr is None:
        return {"label": "unknown", "confidence": 0.0}
    excess = stock_cagr - median_cagr
    if excess >= 0.03:
        label, conf = "outperforming", 0.80
    elif excess <= -0.03:
        label, conf = "lagging", 0.80
    else:
        label, conf = "inline", 0.65
    return {
        "label": label,
        "confidence": conf,
        "stock_cagr_pct": round(stock_cagr * 100, 1),
        "sector_median_cagr_pct": round(median_cagr * 100, 1),
        "excess_pct": round(excess * 100, 1),
    }


def _doc_priority(doc_type: str | None) -> int:
    if not doc_type:
        return 9
    return DOC_TYPE_PRIORITY.get(str(doc_type).upper().strip(), 9)


def _coerce_json_obj(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            obj = json.loads(value)
            if isinstance(obj, dict):
                return obj
        except Exception:
            return {}
    return {}


def _resolve_evidence_content(base_content: str, metadata_json: Any) -> str:
    content = (base_content or "")
    if not ANALYST_EVIDENCE_USE_OBJECT_STORE:
        return content
    if len(content) >= int(ANALYST_EVIDENCE_DOC_TARGET_CHARS):
        return content

    md = _coerce_json_obj(metadata_json)
    os_md = md.get("object_store")
    if not isinstance(os_md, dict):
        return content
    txt_ref = os_md.get("text")
    if not isinstance(txt_ref, dict):
        return content

    try:
        pulled = object_store.get_gzip_text(
            key=txt_ref.get("key"),
            uri=txt_ref.get("uri"),
            bucket=txt_ref.get("bucket"),
        )
        return pulled or content
    except Exception as e:
        log.debug("Analyst evidence object-store fallback failed: %s", e)
        return content


def _fetch_evidence(symbol: str, screener_run_ts: datetime) -> list[dict[str, Any]]:
    """
    Narrative evidence from company_docs.
    Prefer docs tied to the same target_run_ts as the screener run.
    """
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT id, doc_type, section, source, source_url, title, published_at, ingested_at, content, metadata_json
                FROM company_docs
                WHERE symbol = :sym
                  AND (
                    target_run_ts = :srt
                    OR target_run_ts IS NULL
                  )
                ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
                LIMIT :lim
                """
            ),
            {"sym": symbol, "srt": screener_run_ts, "lim": int(EVIDENCE_MAX_DOCS * 3)},
        ).mappings().all()

        # Backward-compatible fallback for legacy data where target_run_ts alignment differs.
        if not rows:
            rows = conn.execute(
                text(
                    """
                    SELECT id, doc_type, section, source, source_url, title, published_at, ingested_at, content, metadata_json
                    FROM company_docs
                    WHERE symbol = :sym
                    ORDER BY published_at DESC NULLS LAST, ingested_at DESC NULLS LAST
                    LIMIT :lim
                    """
                ),
                {"sym": symbol, "lim": int(EVIDENCE_MAX_DOCS * 3)},
            ).mappings().all()

    docs = [dict(r) for r in rows]

    def _sort_key(d: dict[str, Any]):
        pub = d.get("published_at") or d.get("ingested_at")
        return (pub is None, -(pub.timestamp() if isinstance(pub, datetime) else 0), _doc_priority(d.get("doc_type")))

    docs.sort(key=_sort_key)

    selected: list[dict[str, Any]] = []

    for d in docs:
        dt = (d.get("doc_type") or "").upper().strip()
        if dt in ("10-K", "20-F"):
            selected.append(d)
            break

    for d in docs:
        dt = (d.get("doc_type") or "").upper().strip()
        if dt == "10-Q" and d not in selected:
            selected.append(d)
            break

    for d in docs:
        if len(selected) >= EVIDENCE_MAX_DOCS:
            break
        if d in selected:
            continue
        selected.append(d)

    out: list[dict[str, Any]] = []
    doc_max_chars = max(1000, int(ANALYST_EVIDENCE_DOC_MAX_CHARS))
    excerpt_chars = max(1000, min(int(EVIDENCE_EXCERPT_CHARS), doc_max_chars))
    remaining_budget = max(excerpt_chars, int(ANALYST_EVIDENCE_TOTAL_CHARS_BUDGET))
    for r in selected[:EVIDENCE_MAX_DOCS]:
        if remaining_budget <= 0:
            break
        raw_content = _resolve_evidence_content(r.get("content") or "", r.get("metadata_json"))
        if len(raw_content) > doc_max_chars:
            raw_content = raw_content[:doc_max_chars]
        if len(raw_content) > excerpt_chars:
            raw_content = raw_content[:excerpt_chars]
        if len(raw_content) > remaining_budget:
            raw_content = raw_content[:remaining_budget]
        remaining_budget -= len(raw_content)
        out.append(
            {
                "id": r.get("id"),
                "doc_type": r.get("doc_type"),
                "section": r.get("section"),
                "source": r.get("source"),
                "source_url": r.get("source_url"),
                "title": r.get("title"),
                "published_at": r.get("published_at"),
                "content": raw_content,
            }
        )
    return out


# -------------------------
# Facts channel: deterministic signals (company_facts)
# -------------------------
def _concepts_from_env(env: str, default: list[str]) -> list[str]:
    if env:
        return [x.strip() for x in env.split(",") if x.strip()]
    return default


REVENUE_CONCEPTS = _concepts_from_env(
    _FACTS_REVENUE_CONCEPTS_ENV,
    [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        # IFRS concepts (foreign filers using 20-F)
        "RevenueFromContractsWithCustomers",
        "Revenue",
    ],
)

PROFIT_CONCEPTS = _concepts_from_env(
    _FACTS_PROFIT_CONCEPTS_ENV,
    [
        "NetIncomeLoss",
        "ProfitLoss",
        "IncomeLossFromContinuingOperations",
        # IFRS concepts (foreign filers using 20-F)
        "ProfitLossAttributableToOwnersOfParent",
        "ComprehensiveIncomeAttributableToOwnersOfParent",
    ],
)

FCF_CONCEPTS = _concepts_from_env(
    _FACTS_FCF_CONCEPTS_ENV,
    [
        "NetCashProvidedByUsedInOperatingActivities",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "CapitalExpenditures",  # sometimes used
        # IFRS concepts (foreign filers using 20-F)
        "CashFlowsFromUsedInOperatingActivities",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ],
)


def _fetch_facts_series(
    symbol: str,
    facts_ref_ts: datetime,
    concepts: list[str],
    *,
    max_periods: int,
    unit: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """
    Return {concept: [ {period_end, value, unit, form, filed, accn, fp, fy, label, frame}, ... ]} newest->oldest.

    Canonicalizes duplicates per period (segment/dimension variants) by selecting one "best" row:
      - prefer frame present
      - then biggest absolute value (consolidated totals tend to dominate)
      - then newest filed
    """
    if not ANALYST_FACTS_ENABLED or not concepts:
        return {}

    unit = (unit or "").strip() or None
    lim = max(0, int(max_periods or 0))
    facts_tables = ["company_facts_canonical", "company_facts"] if _facts_canonical_available() else ["company_facts"]

    # If you want to restrict to us-gaap only, uncomment taxonomy predicate
    # AND taxonomy = 'us-gaap'
    def _select_rows_for_target(
        conn,
        table_name: str,
        target_clause: str,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        sql = f"""
      WITH ranked AS (
        SELECT
          concept,
          label,
          unit,
          value,
          period_end,
          fy,
          fp,
          form,
          filed,
          accn,
          frame,
          ROW_NUMBER() OVER (
            PARTITION BY concept, unit, period_end, fy, fp, form
            ORDER BY
              CASE WHEN frame IS NOT NULL AND frame <> '' THEN 0 ELSE 1 END ASC,
              ABS(COALESCE(value, 0)) DESC,
              filed DESC NULLS LAST
          ) AS rn
        FROM {table_name}
        WHERE symbol = :sym
          AND {target_clause}
          AND concept = ANY(:concepts)
          AND value IS NOT NULL
        """

        if unit and ANALYST_FACTS_REQUIRE_UNIT:
            sql += " AND unit = :unit"

        sql += """
      )
      SELECT
        concept, label, unit, value, period_end, fy, fp, form, filed, accn, frame
      FROM ranked
      WHERE rn = 1
      ORDER BY period_end DESC NULLS LAST, filed DESC NULLS LAST
    """
        return conn.execute(text(sql), params).mappings().all()

    base_params: dict[str, Any] = {"sym": symbol, "concepts": concepts}
    if unit and ANALYST_FACTS_REQUIRE_UNIT:
        base_params["unit"] = unit

    def _fetch_with_table(conn, table_name: str) -> list[dict[str, Any]]:
        rows_local: list[dict[str, Any]] = _select_rows_for_target(
            conn,
            table_name,
            "target_run_ts = :target_ts",
            {**base_params, "target_ts": facts_ref_ts},
        )

        if not rows_local:
            nearest_ts = conn.execute(
                text(
                    f"""
                    SELECT MAX(target_run_ts) AS ts
                    FROM {table_name}
                    WHERE symbol = :sym
                      AND concept = ANY(:concepts)
                      AND target_run_ts <= :target_ts
                    """
                ),
                {**base_params, "target_ts": facts_ref_ts},
            ).scalar()
            if nearest_ts is not None:
                rows_local = _select_rows_for_target(
                    conn,
                    table_name,
                    "target_run_ts = :target_ts",
                    {**base_params, "target_ts": nearest_ts},
                )

        if not rows_local:
            latest_ts = conn.execute(
                text(
                    f"""
                    SELECT MAX(target_run_ts) AS ts
                    FROM {table_name}
                    WHERE symbol = :sym
                      AND concept = ANY(:concepts)
                    """
                ),
                base_params,
            ).scalar()
            if latest_ts is not None:
                rows_local = _select_rows_for_target(
                    conn,
                    table_name,
                    "target_run_ts = :target_ts",
                    {**base_params, "target_ts": latest_ts},
                )

        if not rows_local:
            rows_local = _select_rows_for_target(conn, table_name, "target_run_ts IS NULL", base_params)

        return rows_local

    rows: list[dict[str, Any]] = []
    with get_engine().connect() as conn:
        for table_name in facts_tables:
            rows = _fetch_with_table(conn, table_name)
            if rows:
                break

    grouped: dict[str, list[dict[str, Any]]] = {c: [] for c in concepts}

    for r in rows:
        c = (r.get("concept") or "").strip()
        if not c:
            continue

        v = _safe_float(r.get("value"))
        if v is None:
            continue

        grouped.setdefault(c, []).append(
            {
                "concept": c,
                "label": r.get("label"),
                "unit": r.get("unit"),
                "value": v,
                "period_end": r.get("period_end"),
                "fy": r.get("fy"),
                "fp": r.get("fp"),
                "form": r.get("form"),
                "filed": r.get("filed"),
                "accn": r.get("accn"),
                "frame": r.get("frame"),
            }
        )

    # cap per concept (already sorted newest->oldest by SQL order)
    for c in list(grouped.keys()):
        grouped[c] = grouped[c][:lim]

    return {c: s for c, s in grouped.items() if s}


def _pick_best_series(series_by_concept: dict[str, list[dict[str, Any]]]) -> tuple[str | None, list[dict[str, Any]]]:
    """
    Choose the "best" concept series: prefer more points, then newest period_end.
    """
    best_c = None
    best = []
    best_score = (-1, -1.0)
    for c, s in series_by_concept.items():
        if not s:
            continue
        n = len(s)
        newest = s[0].get("period_end")
        newest_ts = newest.timestamp() if isinstance(newest, datetime) else 0.0
        score = (n, newest_ts)
        if score > best_score:
            best_score = score
            best_c = c
            best = s
    return best_c, best


def _trend_label_from_series(values_newest_first: list[float]) -> tuple[str, float]:
    """
    Determine trend label from values (newest first).
    Returns (label, strength_0_1).
    """
    if len(values_newest_first) < ANALYST_FACTS_MIN_POINTS:
        return ("unknown", 0.0)

    # Use last 3 points (newest -> older) for a simple monotonicity check
    v0, v1, v2 = values_newest_first[0], values_newest_first[1], values_newest_first[2]

    # avoid division by ~0
    def rel_change(a: float, b: float) -> float:
        denom = abs(b) if abs(b) > 1e-9 else 1.0
        return (a - b) / denom

    c01 = rel_change(v0, v1)
    c12 = rel_change(v1, v2)

    # thresholds
    up = 0.05
    down = -0.05

    if c01 > up and c12 > up:
        return ("improving", min(1.0, 0.6 + abs(c01) + abs(c12)))
    if c01 < down and c12 < down:
        return ("deteriorating", min(1.0, 0.6 + abs(c01) + abs(c12)))

    # flat / mixed
    if abs(c01) <= up and abs(c12) <= up:
        return ("flat", 0.6)

    # mild direction based on net change vs v2
    c02 = rel_change(v0, v2)
    if c02 > up:
        return ("improving", min(1.0, 0.45 + abs(c02)))
    if c02 < down:
        return ("deteriorating", min(1.0, 0.45 + abs(c02)))
    return ("flat", 0.4)


def _profit_trend_from_net_income(values_newest_first: list[float]) -> tuple[str, float]:
    """
    Profitability trend: if net income improving/deteriorating; handle sign flips.
    """
    if len(values_newest_first) < ANALYST_FACTS_MIN_POINTS:
        return ("unknown", 0.0)

    v0, v1, v2 = values_newest_first[0], values_newest_first[1], values_newest_first[2]

    # if losses becoming less negative -> improving
    # if profits shrinking or losses deepening -> deteriorating
    if v0 > v1 and v1 > v2:
        return ("improving", 0.7)
    if v0 < v1 and v1 < v2:
        return ("deteriorating", 0.7)

    # sign flip heuristic
    if v2 < 0 <= v0:
        return ("improving", 0.75)
    if v2 >= 0 > v0:
        return ("deteriorating", 0.75)

    # otherwise, use generic trend
    return _trend_label_from_series(values_newest_first)


def _compute_fcf_series(
    cfo_series: list[dict[str, Any]],
    capex_series: list[dict[str, Any]],
) -> list[float]:
    if not cfo_series or not capex_series:
        return []

    def keyrow(r: dict[str, Any]) -> str | None:
        pe = r.get("period_end")
        if not isinstance(pe, datetime):
            return None
        return f"{pe.date().isoformat()}|{r.get('fy')}|{r.get('fp')}|{r.get('form')}|{r.get('unit')}"

    capex_by_key: dict[str, float] = {}
    for r in capex_series:
        k = keyrow(r)
        if not k:
            continue
        capex_by_key[k] = float(r["value"])

    out: list[float] = []
    for r in cfo_series:
        k = keyrow(r)
        if not k or k not in capex_by_key:
            continue

        cfo = float(r["value"])
        capex = float(capex_by_key[k])

        # If capex is negative (cash outflow), FCF = CFO + capex
        if capex < 0:
            fcf = cfo + capex
        else:
            fcf = cfo - capex

        out.append(fcf)

    return out



def _facts_signals(symbol: str, facts_ref_ts: datetime) -> dict[str, Any]:
    """
    Produce deterministic signals from company_facts.
    Output schema matches the LLM 'signals' shape, plus supporting 'facts' payload.
    """
    if not ANALYST_FACTS_ENABLED:
        return {"enabled": False}

    revenue_series_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        REVENUE_CONCEPTS,
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    profit_series_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        PROFIT_CONCEPTS,
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    # For FCF we need CFO + CapEx concepts (two streams)
    cfo_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["NetCashProvidedByUsedInOperatingActivities"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    capex_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["PaymentsToAcquirePropertyPlantAndEquipment", "CapitalExpenditures"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    # For interest coverage: EBIT (OperatingIncomeLoss) / InterestExpense
    ebit_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["OperatingIncomeLoss"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    interest_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["InterestExpense", "InterestExpenseDebt"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    # For working capital: AR, Inventory, AP (for DSO/DIO/DPO trends)
    ar_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["AccountsReceivableNetCurrent"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    inv_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["InventoryNet"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )
    cogs_by = _fetch_facts_series(
        symbol,
        facts_ref_ts,
        ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
        max_periods=ANALYST_FACTS_MAX_PERIODS,
        unit=ANALYST_FACTS_TARGET_UNIT,
    )

    rev_concept, rev_series = _pick_best_series(revenue_series_by)
    prof_concept, prof_series = _pick_best_series(profit_series_by)

    # FCF pick: best capex concept, but CFO concept fixed
    _, cfo_series = _pick_best_series(cfo_by)
    capex_concept, capex_series = _pick_best_series(capex_by)
    _, ebit_series = _pick_best_series(ebit_by)
    _, interest_series = _pick_best_series(interest_by)
    _, ar_series = _pick_best_series(ar_by)
    _, inv_series = _pick_best_series(inv_by)
    _, cogs_series = _pick_best_series(cogs_by)

    rev_vals = [float(x["value"]) for x in rev_series if "value" in x]
    prof_vals = [float(x["value"]) for x in prof_series if "value" in x]
    cfo_vals = [float(x["value"]) for x in cfo_series if "value" in x]
    ebit_vals = [float(x["value"]) for x in ebit_series if "value" in x]
    interest_vals = [abs(float(x["value"])) for x in interest_series if "value" in x]
    ar_vals = [float(x["value"]) for x in ar_series if "value" in x]
    inv_vals = [float(x["value"]) for x in inv_series if "value" in x]
    cogs_vals = [abs(float(x["value"])) for x in cogs_series if "value" in x]

    rev_label, rev_strength = _trend_label_from_series(rev_vals)
    prof_label, prof_strength = _profit_trend_from_net_income(prof_vals)

    fcf_vals = _compute_fcf_series(cfo_series, capex_series)
    fcf_label, fcf_strength = _trend_label_from_series(fcf_vals)

    def conf(strength: float) -> float:
        # keep deterministic conf conservative unless lots of points
        # strength already 0..1; add small bump if >5 points
        bump = 0.1 if (len(rev_vals) >= 5 or len(prof_vals) >= 5 or len(fcf_vals) >= 5) else 0.0
        return max(0.35, min(0.85, 0.35 + 0.4 * float(strength) + bump))

    # ── Earnings accrual quality: CFO / NI ratio ─────────────────────────────
    accrual_signal: dict[str, Any] = {"label": "unknown", "confidence": 0.0}
    if cfo_vals and prof_vals and len(cfo_vals) >= 2 and len(prof_vals) >= 2:
        ratios = []
        for cfo_v, ni_v in zip(cfo_vals[:4], prof_vals[:4]):
            if ni_v != 0:
                ratios.append(cfo_v / ni_v)
        if ratios:
            avg_ratio = sum(ratios) / len(ratios)
            if avg_ratio > 1.1:
                accrual_label, accrual_conf = "high_quality", 0.70
            elif avg_ratio >= 0.8:
                accrual_label, accrual_conf = "normal", 0.60
            else:
                accrual_label, accrual_conf = "low_quality", 0.70
            accrual_signal = {"label": accrual_label, "confidence": accrual_conf,
                              "cfo_ni_ratio": round(avg_ratio, 2)}

    # ── Interest coverage: EBIT / interest expense ────────────────────────────
    ic_signal: dict[str, Any] = {"label": "unknown", "confidence": 0.0}
    if ebit_vals and interest_vals:
        ebit_latest = ebit_vals[0]
        interest_latest = interest_vals[0]
        if interest_latest > 0:
            coverage = ebit_latest / interest_latest
            if coverage >= 5.0:
                ic_label, ic_conf = "safe", 0.75
            elif coverage >= 2.0:
                ic_label, ic_conf = "adequate", 0.65
            elif coverage >= 0:
                ic_label, ic_conf = "tight", 0.75
            else:
                ic_label, ic_conf = "negative", 0.80
            ic_signal = {"label": ic_label, "confidence": ic_conf,
                         "coverage_ratio": round(coverage, 1)}
        else:
            # No meaningful interest expense — likely debt-free
            ic_signal = {"label": "safe", "confidence": 0.55, "coverage_ratio": None}

    # ── Working capital quality: DSO and DIO trends ────────────────────────────
    # DSO = AR / (Revenue/90).  Rising DSO = receivables stuffing = bad.
    # DIO = Inventory / (COGS/90).  Rising DIO = demand weakness = bad.
    wc_signal: dict[str, Any] = {"label": "unknown", "confidence": 0.0}
    wc_scores: list[int] = []   # +1 improving, -1 deteriorating, 0 stable
    if len(ar_vals) >= 2 and len(rev_vals) >= 2:
        dso_new = ar_vals[0] / (rev_vals[0] / 90) if rev_vals[0] > 0 else None
        dso_old = ar_vals[1] / (rev_vals[1] / 90) if rev_vals[1] > 0 else None
        if dso_new is not None and dso_old is not None and dso_old > 0:
            dso_change_pct = (dso_new - dso_old) / dso_old
            if dso_change_pct > 0.10:    wc_scores.append(-1)  # DSO rising >10%
            elif dso_change_pct < -0.10: wc_scores.append(1)   # DSO falling >10%
            else:                         wc_scores.append(0)
    if len(inv_vals) >= 2 and len(cogs_vals) >= 2:
        dio_new = inv_vals[0] / (cogs_vals[0] / 90) if cogs_vals[0] > 0 else None
        dio_old = inv_vals[1] / (cogs_vals[1] / 90) if cogs_vals[1] > 0 else None
        if dio_new is not None and dio_old is not None and dio_old > 0:
            dio_change_pct = (dio_new - dio_old) / dio_old
            if dio_change_pct > 0.10:    wc_scores.append(-1)  # Inventory building
            elif dio_change_pct < -0.10: wc_scores.append(1)   # Inventory lean
            else:                         wc_scores.append(0)
    if wc_scores:
        net = sum(wc_scores)
        if net >= 1:
            wc_signal = {"label": "improving", "confidence": 0.65}
        elif net <= -1:
            wc_signal = {"label": "deteriorating", "confidence": 0.65}
        else:
            wc_signal = {"label": "stable", "confidence": 0.55}

    signals = {
        "revenue_trend": {"label": rev_label, "confidence": conf(rev_strength) if rev_label != "unknown" else 0.35},
        "profitability_fcf": {
            # prefer FCF if available; else net income trend
            "label": fcf_label if fcf_label != "unknown" else prof_label,
            "confidence": conf(fcf_strength) if fcf_label != "unknown" else (conf(prof_strength) if prof_label != "unknown" else 0.35),
        },
        # Earnings quality and balance sheet signals from facts
        "earnings_accrual_signal": accrual_signal,
        "interest_coverage_signal": ic_signal,
        "working_capital_signal": wc_signal,
        # guidance remains LLM/narrative-driven
    }
    # balance_sheet — derived from interest coverage + working capital (deterministic)
    _ic_lbl = ic_signal.get("label", "unknown") if ic_signal else "unknown"
    _wc_lbl = wc_signal.get("label", "unknown") if wc_signal else "unknown"

    # v2: always fetch balance sheet values for LLM context + net-cash override
    _net_cash_override = False
    _cash_val = 0.0
    _debt_val = 0.0
    _equity_val = 0.0
    _cash_concepts = [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsAndShortTermInvestments",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "ShortTermInvestments",
    ]
    _debt_concepts = [
        "LongTermDebt",
        "LongTermDebtNoncurrent",
        "LongTermDebtAndCapitalLeaseObligations",
        "DebtCurrent",
    ]
    _equity_concepts = [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ]
    if ANALYST_BALANCE_SHEET_V2_ENABLED:
        try:
            cash_by = _fetch_facts_series(
                symbol, facts_ref_ts,
                _cash_concepts,
                max_periods=2, unit=ANALYST_FACTS_TARGET_UNIT,
            )
            debt_by = _fetch_facts_series(
                symbol, facts_ref_ts,
                _debt_concepts,
                max_periods=2, unit=ANALYST_FACTS_TARGET_UNIT,
            )
            equity_by = _fetch_facts_series(
                symbol, facts_ref_ts,
                _equity_concepts,
                max_periods=2, unit=ANALYST_FACTS_TARGET_UNIT,
            )
            _, cash_series = _pick_best_series(cash_by)
            _, debt_series = _pick_best_series(debt_by)
            _, equity_series = _pick_best_series(equity_by)
            _cash_val = float(cash_series[0]["value"]) if cash_series else 0.0
            _debt_val = float(debt_series[0]["value"]) if debt_series else 0.0
            _equity_val = float(equity_series[0]["value"]) if equity_series else 0.0
        except Exception as e:
            log.warning("balance_sheet v2 fetch failed for %s: %s", symbol, e)

        # Net-cash override: only when IC is tight/stressed or WC deteriorating
        if _ic_lbl in ("tight", "stressed") or _wc_lbl == "deteriorating":
            if _cash_val > _debt_val and _cash_val > 0:
                _net_cash_override = True
                if _ic_lbl in ("tight", "stressed"):
                    _ic_lbl = "adequate"
                if _wc_lbl == "deteriorating":
                    _wc_lbl = "stable"
                log.debug("balance_sheet v2: %s net cash ($%.0fB > $%.0fB debt), upgraded ic=%s wc=%s",
                          symbol, _cash_val / 1e9, _debt_val / 1e9, _ic_lbl, _wc_lbl)

    if _ic_lbl in ("strong", "adequate", "safe") and _wc_lbl in ("improving", "stable"):
        signals["balance_sheet"] = {"label": "strong", "confidence": 0.75 if _net_cash_override else 0.70}
    elif _ic_lbl in ("stressed", "negative") or (_ic_lbl == "tight" and _wc_lbl == "deteriorating"):
        # Risky requires stressed/negative coverage, OR tight coverage + deteriorating WC
        signals["balance_sheet"] = {"label": "risky", "confidence": 0.65}
    elif _wc_lbl == "deteriorating":
        # Deteriorating WC alone (with safe/adequate coverage) is not "risky", just pressure
        signals["balance_sheet"] = {"label": "ok", "confidence": 0.55, "note": "working_capital_pressure"}
    elif _ic_lbl != "unknown" or _wc_lbl != "unknown":
        signals["balance_sheet"] = {"label": "ok", "confidence": 0.55}
    else:
        signals["balance_sheet"] = {"label": "unknown", "confidence": 0.30}

    # Post-classification safety net: net-cash companies should never be "risky"
    if signals["balance_sheet"]["label"] == "risky" and not _net_cash_override:
        try:
            cash_by = _fetch_facts_series(
                symbol, facts_ref_ts, _cash_concepts,
                max_periods=2, unit=ANALYST_FACTS_TARGET_UNIT,
            )
            debt_by = _fetch_facts_series(
                symbol, facts_ref_ts, _debt_concepts,
                max_periods=2, unit=ANALYST_FACTS_TARGET_UNIT,
            )
            _, cash_s = _pick_best_series(cash_by)
            _, debt_s = _pick_best_series(debt_by)
            _cv = float(cash_s[0]["value"]) if cash_s else 0.0
            _dv = float(debt_s[0]["value"]) if debt_s else 0.0
            if _cv > 2 * _dv and _cv > 0:
                signals["balance_sheet"] = {"label": "ok", "confidence": 0.55, "note": "net_cash_mitigant"}
                log.info("balance_sheet safety: %s downgraded risky→ok (cash $%.0fB > 2× debt $%.0fB)",
                         symbol, _cv / 1e9, _dv / 1e9)
        except Exception as e:
            log.warning("balance_sheet safety net-cash check failed for %s: %s", symbol, e)

    _facts_n = ANALYST_FACTS_MAX_PERIODS  # env-configurable, default 12
    facts_payload = {
        "revenue": {"concept": rev_concept, "points": rev_series[:_facts_n]},
        "profit": {"concept": prof_concept, "points": prof_series[:_facts_n]},
        "fcf": {
            "cfo_concept": "NetCashProvidedByUsedInOperatingActivities" if cfo_series else None,
            "capex_concept": capex_concept,
            "points_used": min(len(fcf_vals), _facts_n),
            "series_preview": [{"fcf": fcf_vals[i]} for i in range(min(len(fcf_vals), _facts_n))],
        },
        "latest": {
            "revenue": rev_vals[0] if rev_vals else None,
            "profit": prof_vals[0] if prof_vals else None,
            "fcf": fcf_vals[0] if fcf_vals else None,
        },
    }

    # Balance sheet snapshot for LLM context
    _ebit_latest = ebit_vals[0] if ebit_vals else None
    _bs: dict[str, Any] = {}
    if _debt_val:
        _bs["total_debt"] = _debt_val
    if _cash_val:
        _bs["cash"] = _cash_val
    if _debt_val or _cash_val:
        _bs["net_debt"] = _debt_val - _cash_val
    if _equity_val and _equity_val > 0:
        _bs["equity"] = _equity_val
        if _debt_val:
            _bs["debt_to_equity"] = round(_debt_val / _equity_val, 2)
    if _ebit_latest and _ebit_latest > 0 and (_debt_val or _cash_val):
        _bs["net_debt_to_ebit"] = round((_debt_val - _cash_val) / _ebit_latest, 1)
    if _bs:
        facts_payload["balance_sheet"] = _bs

    return {
        "enabled": True,
        "signals": signals,
        "facts": facts_payload,
        "availability": {
            "revenue_points": len(rev_vals),
            "profit_points": len(prof_vals),
            "fcf_points": len(fcf_vals),
        },
    }


def _compute_price_bundle(
    *,
    symbol: str,
    currency: str | None,
    region: str | None,
) -> dict[str, Any]:
    fetch_errors: list[str] = []

    # Phase Q7 (2026-05-13) — force-refresh `market_price_daily` for
    # this symbol before reading its snapshot, then narrow
    # `fetch_price_snapshot`'s stored-staleness cap from 96h (default)
    # to 4h. Pre-Q7 the LA accepted any `market_price_daily` row up to
    # 4 days old without re-syncing the provider, producing the AMZN
    # 2026-05-12 case where `analysis_price` was captured as $198.79
    # against an actual close of $265.82 (a stale prior-week row sat
    # in `market_price_daily` during the LA run window).
    #
    # `ensure_fresh` is a best-effort warm — it returns quickly even
    # on provider failure (next step will fall through to live
    # providers via fetch_price_snapshot's chain). The 4h cap then
    # gates the stored read so a freshly-warmed row is preferred but
    # anything older is bypassed in favor of a live provider quote.
    try:
        from .pipeline_orchestrator import ensure_fresh
        ensure_fresh(symbol, sources=["price"], region=region or "us")
    except Exception as _pf_e:
        # Non-fatal — fetch_price_snapshot's provider chain still
        # works without a pre-warm. We just lose the "fresh write"
        # guarantee for this LA invocation.
        log.debug("LA pre-snapshot price refresh failed for %s: %s", symbol, _pf_e)

    try:
        snapshot_obj = market_data.fetch_price_snapshot(
            symbol,
            currency=currency,
            region=region,
            max_stored_age_hours=4,
            allow_stale_store_fallback=True,
        )
        if snapshot_obj is None:
            # A raised error was recorded here; a None return was not, so a
            # missing price left no trace and the caller's older fallback took
            # over silently.
            fetch_errors.append("price_snapshot:none_returned")
    except Exception as e:
        snapshot_obj = None
        fetch_errors.append(f"price_snapshot:{e}")
    try:
        history, history_source = market_data.fetch_daily_history_with_source(
            symbol,
            lookback_days=400,
            region=region,
        )
    except Exception as e:
        history = []
        history_source = None
        fetch_errors.append(f"price_history:{e}")
    try:
        consensus = market_data.fetch_sell_side_consensus(symbol, region=region)
    except Exception as e:
        consensus = None
        fetch_errors.append(f"sell_side_consensus:{e}")
    try:
        earnings_quality = market_data.fetch_earnings_quality(symbol, region=region)
    except Exception as e:
        earnings_quality = None
        fetch_errors.append(f"earnings_quality:{e}")
    if history:
        _store_price_history(
            symbol=symbol,
            history=history,
            currency=currency,
            source=history_source or "unknown",
            region=region,
        )

    if snapshot_obj:
        price_snapshot = {
            "price": snapshot_obj.price,
            "currency": snapshot_obj.currency,
            "asof_ts": snapshot_obj.asof_ts,
            "source": snapshot_obj.source,
        }
    else:
        price_snapshot = {"price": None, "currency": currency, "source": "none"}

    # Enrich price_snapshot with market metrics from FMP profile (primary) + Finnhub (fallback)
    # This populates beta, 52w high/low, div yield, market cap for the research card
    if True:
        try:
            from ..integrations.fmp import get_company_profile as _get_fmp_profile
            prof = _get_fmp_profile(symbol)
            if prof:
                price_snapshot["beta"] = _safe_float(prof.get("beta"))
                rng = prof.get("range", "")
                if rng and "-" in rng:
                    parts = rng.split("-")
                    price_snapshot["52w_low"] = _safe_float(parts[0].strip())
                    price_snapshot["52w_high"] = _safe_float(parts[1].strip())
                price_snapshot["div_yield"] = _safe_float(prof.get("lastDiv"))
                # Phase 7.24/Bug (split-related) — FMP profile uses key
                # `marketCap`; legacy code read `mktCap` and always got
                # None. Accept both so upgraded rows populate correctly.
                mktcap = _safe_float(prof.get("marketCap")) or _safe_float(prof.get("mktCap"))
                if mktcap:
                    price_snapshot["market_cap"] = mktcap
        except Exception:
            pass
        # Finnhub fallback for any still-missing fields.
        # Phase 7.24/Bug (split-related): was previously gated on
        # `if not beta`, which meant market_cap enrichment was skipped
        # whenever beta was present. That left high-priced symbols
        # (NFLX/NOW/BKNG) with a stale cached market_cap on refreshed
        # snapshots. Gate each field independently now, and pull
        # market_cap from Finnhub's `marketCapitalization` (in MILLIONS
        # — multiply by 1e6 to get raw dollars).
        needs_any = (
            not price_snapshot.get("beta")
            or price_snapshot.get("market_cap") is None
            or not price_snapshot.get("52w_high")
            or not price_snapshot.get("52w_low")
            or not price_snapshot.get("div_yield")
        )
        if needs_any:
            try:
                from ..integrations.finnhub import get_basic_financials as _get_bf
                bf = _get_bf(symbol)
                if bf:
                    if not price_snapshot.get("beta"):
                        price_snapshot["beta"] = _safe_float(bf.get("beta"))
                    if not price_snapshot.get("52w_high"):
                        price_snapshot["52w_high"] = _safe_float(bf.get("52WeekHigh"))
                    if not price_snapshot.get("52w_low"):
                        price_snapshot["52w_low"] = _safe_float(bf.get("52WeekLow"))
                    if not price_snapshot.get("div_yield"):
                        price_snapshot["div_yield"] = _safe_float(bf.get("dividendYieldIndicatedAnnual"))
                    if price_snapshot.get("market_cap") is None:
                        mc_mil = _safe_float(bf.get("marketCapitalization"))
                        if mc_mil and mc_mil > 0:
                            price_snapshot["market_cap"] = mc_mil * 1_000_000.0
            except Exception:
                pass

    price_signals = market_data.compute_price_signals(history)
    stale = market_data.price_is_stale(
        price_snapshot.get("asof_ts") if price_snapshot else None,
        stale_hours=PRICE_STALE_HOURS,
    )
    if not price_snapshot:
        price_sanity = "unknown"
        price_sanity_detail = "missing"
    elif (price_snapshot.get("source") or "").endswith("_delayed"):
        price_sanity = "unknown"
        price_sanity_detail = "delayed_source"
    elif stale:
        price_sanity = "unknown"
        price_sanity_detail = "stale"
    else:
        price_sanity = "ok"
        price_sanity_detail = "fresh"

    return {
        "price_snapshot": price_snapshot,
        "price_signals": price_signals,
        "price_sanity": price_sanity,
        "price_sanity_detail": price_sanity_detail,
        "sell_side_consensus": consensus,
        "earnings_quality": earnings_quality,
        "history_points": len(history),
        "fetch_errors": fetch_errors,
    }


def _safe_pct(val: float | None) -> float | None:
    if val is None or not isinstance(val, (int, float)):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return float(val)


def _compute_valuation_signals(
    *,
    screen_row: dict[str, Any],
    facts_out: dict[str, Any],
    price_snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    price = _safe_float((price_snapshot or {}).get("price"))
    market_cap = _safe_float(screen_row.get("market_cap"))
    pe_fwd = _safe_float(screen_row.get("pe_fwd"))
    ev_ebitda = _safe_float(screen_row.get("ev_ebitda"))
    ps_fwd = _safe_float(screen_row.get("ps_fwd"))

    # Fallback: compute forward PE from consensus_estimates (FMP data)
    if not pe_fwd and price and price > 0:
        try:
            sym = screen_row.get("symbol", "")
            eng = get_engine()
            with eng.connect() as _conn:
                _row = _conn.execute(text("""
                    SELECT eps_est_mean, rev_est_mean FROM consensus_estimates
                    WHERE symbol = :sym AND eps_est_mean IS NOT NULL AND eps_est_mean > 0
                    ORDER BY period_end ASC LIMIT 1
                """), {"sym": sym}).fetchone()
                if _row:
                    _eps = _safe_float(_row[0])
                    _rev = _safe_float(_row[1])
                    if _eps and _eps > 0:
                        pe_fwd = price / _eps
                        log.debug("pe_fwd from consensus: %s = %.1f / %.2f = %.1f", sym, price, _eps, pe_fwd)
                    if not ps_fwd and _rev and _rev > 0 and market_cap and market_cap > 0:
                        ps_fwd = market_cap / _rev
        except Exception as e:
            log.debug("consensus fallback failed for %s: %s", screen_row.get("symbol"), e)

    latest_fcf = None
    latest_profit = None
    facts_latest = (facts_out.get("facts") or {}).get("latest") if isinstance(facts_out, dict) else None
    if isinstance(facts_latest, dict):
        latest_fcf = _safe_float(facts_latest.get("fcf"))
        latest_profit = _safe_float(facts_latest.get("profit"))

    # EV/EBITDA fallback: compute from company_facts when screener data is missing (review issue #5)
    if not ev_ebitda and market_cap and market_cap > 0 and isinstance(facts_latest, dict):
        _ebitda = _safe_float(facts_latest.get("ebitda"))
        _total_debt = _safe_float(facts_latest.get("total_debt") or facts_latest.get("LongTermDebt"))
        _cash = _safe_float(facts_latest.get("cash") or facts_latest.get("CashAndCashEquivalentsAtCarryingValue"))
        if _ebitda and _ebitda > 0:
            _debt = _total_debt or 0.0
            _cash_val = _cash or 0.0
            _ev = market_cap + _debt - _cash_val
            if _ev > 0:
                ev_ebitda = _ev / _ebitda
                log.debug("ev_ebitda computed from facts: %s = %.1f", screen_row.get("symbol"), ev_ebitda)

    # Fallback market cap: price × shares outstanding from company_facts
    if market_cap is None and price and isinstance(facts_out, dict):
        _all_facts = facts_out.get("facts") or {}
        _shares = _safe_float(
            _all_facts.get("shares_outstanding")
            or _all_facts.get("EntityCommonStockSharesOutstanding")
            or (facts_latest or {}).get("shares_outstanding")
        )
        if _shares and _shares > 0:
            market_cap = price * _shares

    # Normalize earnings from recent profit series to reduce one-off quarter noise.
    profit_points = ((facts_out.get("facts") or {}).get("profit") or {}).get("points") if isinstance(facts_out, dict) else []
    profit_vals: list[float] = []
    if isinstance(profit_points, list):
        for row in profit_points:
            if isinstance(row, dict):
                val = _safe_float(row.get("value"))
                if val is not None:
                    profit_vals.append(val)
    normalized_earnings = latest_profit
    if profit_vals:
        positive_vals = [v for v in profit_vals if v > 0]
        if positive_vals:
            med = _median(positive_vals)
            if med is not None and latest_profit and latest_profit > 0:
                normalized_earnings = 0.65 * med + 0.35 * latest_profit
            elif med is not None:
                normalized_earnings = med

    fcf_yield = None
    if market_cap and latest_fcf and market_cap > 0:
        fcf_yield = latest_fcf / market_cap
    earnings_yield = None
    if market_cap and normalized_earnings and market_cap > 0:
        earnings_yield = normalized_earnings / market_cap

    # Reverse DCF: what growth rate does the market imply?
    # Solve for g where: price = FCF * (1+g) / (wacc - g) * [1 - ((1+g)/(1+wacc))^5] + terminal
    # Simplified: implied_growth = (price * wacc - FCF) / (price + FCF * 5) approximately
    reverse_dcf_implied_growth: float | None = None
    if price and latest_fcf and latest_fcf > 0 and market_cap and market_cap > 0:
        try:
            fcf_per_share = latest_fcf / (market_cap / price) if market_cap / price > 0 else None
            if fcf_per_share and fcf_per_share > 0:
                wacc = 0.10  # 10% default discount rate
                # Iterative solve: find g where NPV of 5yr FCF + terminal = price
                best_g = 0.0
                best_err = abs(price)
                for g_bp in range(-500, 3000, 25):  # -5% to 30% in 0.25% steps
                    g = g_bp / 10000.0
                    if g >= wacc:
                        continue
                    npv = 0.0
                    fcf_t = fcf_per_share
                    for yr in range(1, 6):
                        fcf_t *= (1.0 + g)
                        npv += fcf_t / ((1.0 + wacc) ** yr)
                    terminal = fcf_t * (1.0 + min(g, 0.025)) / (wacc - min(g, 0.025))
                    npv += terminal / ((1.0 + wacc) ** 5)
                    err = abs(npv - price)
                    if err < best_err:
                        best_err = err
                        best_g = g
                reverse_dcf_implied_growth = round(best_g, 4)
        except Exception:
            pass

    # ── Forward EPS growth (for PEG anchor) ──────────────────────────────
    fwd_eps_growth = None
    try:
        sym = screen_row.get("symbol", "")
        eng = get_engine()
        with eng.connect() as _conn:
            _eps_rows = _conn.execute(text("""
                SELECT DISTINCT ON (period_end) period_end, eps_est_mean
                FROM consensus_estimates
                WHERE symbol = :sym AND eps_est_mean IS NOT NULL AND eps_est_mean > 0
                ORDER BY period_end ASC LIMIT 3
            """), {"sym": sym}).fetchall()
            if len(_eps_rows) >= 2:
                _eps_now = _safe_float(_eps_rows[0][1])
                _eps_fwd = _safe_float(_eps_rows[1][1])
                if _eps_now and _eps_fwd and _eps_now > 0:
                    fwd_eps_growth = (_eps_fwd / _eps_now) - 1.0
                    log.debug("fwd_eps_growth %s: %.1f%%", sym, fwd_eps_growth * 100)
    except Exception as e:
        log.debug("fwd_eps_growth failed for %s: %s", screen_row.get("symbol"), e)

    # ── Historical PE median (for self-relative anchor) ────────────────
    # Method 1: Use actual historical EPS from SEC filings paired with price history.
    # Method 2 (fallback): Scale current PE by historical price range.
    historical_pe_median = None
    try:
        sym = screen_row.get("symbol", "")
        if pe_fwd and pe_fwd > 0:
            eng = get_engine()
            with eng.connect() as _conn:
                # Try Method 1: actual historical EPS from company_facts_canonical
                _eps_rows = _conn.execute(text("""
                    SELECT value, period_end FROM company_facts_canonical
                    WHERE symbol = :sym
                      AND concept IN ('EarningsPerShareDiluted', 'EarningsPerShareBasicAndDiluted')
                      AND fp = 'FY'
                      AND value IS NOT NULL AND value > 0
                    ORDER BY period_end DESC
                    LIMIT 5
                """), {"sym": sym}).fetchall()

                if len(_eps_rows) >= 2:
                    # Get price at each fiscal year end
                    _actual_pes = []
                    for eps_row in _eps_rows:
                        _eps_val = _safe_float(eps_row[0])
                        _pe_date = eps_row[1]
                        if not _eps_val or _eps_val <= 0:
                            continue
                        _hist_price = _conn.execute(text("""
                            SELECT close FROM market_price_daily
                            WHERE symbol = :sym AND close > 0
                              AND ts >= :dt - interval '7 days'
                              AND ts <= :dt + interval '30 days'
                            ORDER BY ts ASC LIMIT 1
                        """), {"sym": sym, "dt": _pe_date}).fetchone()
                        if _hist_price:
                            _hp = _safe_float(_hist_price[0])
                            if _hp and _hp > 0:
                                _pe = _hp / _eps_val
                                if 3.0 <= _pe <= 150.0:
                                    _actual_pes.append(_pe)
                    if len(_actual_pes) >= 2:
                        historical_pe_median = _median(_actual_pes)
                        log.debug("hist_pe_median %s: %.1f (actual EPS, %d FY)", sym, historical_pe_median, len(_actual_pes))

                # Method 2 fallback: scale by price range
                if historical_pe_median is None:
                    _price_rows = _conn.execute(text("""
                        SELECT close FROM market_price_daily
                        WHERE symbol = :sym AND close > 0
                          AND ts > now() - interval '3 years'
                        ORDER BY ts ASC
                    """), {"sym": sym}).fetchall()
                    if len(_price_rows) >= 30:
                        _step = max(1, len(_price_rows) // 36)
                        _closes = [_safe_float(r[0]) for r in _price_rows[::_step] if _safe_float(r[0])]
                        if _closes and price and price > 0:
                            pe_price_ratio = pe_fwd / price
                            _hist_pes = [c * pe_price_ratio for c in _closes if c > 0]
                            _hist_pes = [p for p in _hist_pes if 3.0 <= p <= 150.0]
                            if len(_hist_pes) >= 5:
                                historical_pe_median = _median(_hist_pes)
                                log.debug("hist_pe_median %s: %.1f (price-scaled, %d pts)", sym, historical_pe_median, len(_hist_pes))
    except Exception as e:
        log.debug("historical_pe_median failed for %s: %s", screen_row.get("symbol"), e)

    valuation = {
        "pe_fwd": pe_fwd,
        "ps_fwd": ps_fwd,
        "ev_ebitda": ev_ebitda,
        "earnings_yield": earnings_yield,
        "latest_profit": latest_profit,
        "normalized_earnings": normalized_earnings,
        "fcf_yield": fcf_yield,
        "latest_fcf": latest_fcf,
        "market_cap": market_cap,
        "price": price,
        "vol_1y": _safe_float(screen_row.get("vol_1y")),
        "rev_cagr_3y": _safe_float(screen_row.get("rev_cagr_3y")),
        "reverse_dcf_implied_growth": reverse_dcf_implied_growth,
        "fwd_eps_growth": fwd_eps_growth,
        "historical_pe_median": historical_pe_median,
        "consensus_eps_trajectory": screen_row.get("consensus_eps_trajectory"),
        "beta": _safe_float(screen_row.get("beta")),
        "source": "screen_results+company_facts+consensus",
    }

    return valuation


def _estimate_series_growth(values_newest_first: list[float]) -> float | None:
    vals = [float(v) for v in values_newest_first if isinstance(v, (int, float))]
    if len(vals) < 3:
        return None
    latest = vals[0]
    oldest = vals[min(len(vals) - 1, 5)]
    if latest <= 0 or oldest <= 0:
        return None
    periods = min(len(vals) - 1, 5)
    if periods <= 0:
        return None
    try:
        growth = (latest / oldest) ** (1.0 / periods) - 1.0
    except Exception:
        return None
    return _clamp(growth, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)


def _normalized_fcf_and_growth(
    valuation: dict[str, Any],
    facts_out: dict[str, Any] | None,
    *,
    fwd_growth_pct: float | None = None,
) -> tuple[float | None, float | None]:
    latest_fcf = _safe_float(valuation.get("latest_fcf"))
    facts = (facts_out or {}).get("facts") if isinstance(facts_out, dict) else {}
    fcf_series_preview = ((facts or {}).get("fcf") or {}).get("series_preview") if isinstance(facts, dict) else []
    fcf_vals = []
    if isinstance(fcf_series_preview, list):
        for row in fcf_series_preview:
            if isinstance(row, dict):
                val = _safe_float(row.get("fcf"))
                if val is not None:
                    fcf_vals.append(val)

    normalized_fcf = latest_fcf
    if fcf_vals:
        positive_vals = [v for v in fcf_vals if v > 0]
        if positive_vals:
            med = _median(positive_vals)
            if med is not None and latest_fcf and latest_fcf > 0:
                # Stabilize noisy quarter-to-quarter FCF.
                normalized_fcf = 0.65 * med + 0.35 * latest_fcf
            elif med is not None:
                normalized_fcf = med

    growth = _estimate_series_growth(fcf_vals)
    if growth is None:
        rev_points = ((facts or {}).get("revenue") or {}).get("points") if isinstance(facts, dict) else []
        rev_vals = []
        if isinstance(rev_points, list):
            for row in rev_points:
                if isinstance(row, dict):
                    val = _safe_float(row.get("value"))
                    if val is not None:
                        rev_vals.append(val)
        growth = _estimate_series_growth(rev_vals)

    # Use consensus forward EPS growth when available.
    # Priority: fwd_growth_pct (passed in) > fwd_eps_growth (from valuation dict)
    _fwd = fwd_growth_pct
    if _fwd is None:
        _fwd = _safe_float(valuation.get("fwd_eps_growth"))
    if _fwd is not None and growth is not None:
        growth = 0.65 * _fwd + 0.35 * growth
    elif _fwd is not None:
        growth = _fwd
    if growth is not None:
        growth = _clamp(growth, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)

    return normalized_fcf, growth


def _discount_rate_from_vol(vol_1y: float | None) -> float:
    if vol_1y is None or vol_1y <= 0:
        return 0.11
    # Volatility-aware discount rate; deterministic and bounded.
    return _clamp(TARGET_DCF_BASE_RF + TARGET_DCF_BASE_ERP + 0.35 * vol_1y, 0.09, 0.16)


def _dcf_cap_two_stage(*, fcf0: float, growth_start: float, growth_end: float, discount_rate: float, years: int) -> tuple[float, float]:
    pv = 0.0
    g0 = _clamp(growth_start, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)
    g1 = _clamp(growth_end, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)
    r = max(0.06, discount_rate)
    fcf_t = fcf0

    for t in range(1, max(2, years) + 1):
        alpha = (t - 1) / max(1, years - 1)
        g_t = g0 + (g1 - g0) * alpha
        fcf_t *= (1.0 + g_t)
        pv += fcf_t / ((1.0 + r) ** t)

    tg = _clamp(0.018 + 0.2 * max(0.0, g1), TARGET_DCF_TG_MIN, TARGET_DCF_TG_MAX)
    terminal = fcf_t * (1.0 + tg) / max(0.01, (r - tg))
    pv += terminal / ((1.0 + r) ** max(2, years))
    return max(0.0, pv), tg


def _apply_valuation_methodology_overlay(policy: dict[str, Any], valuation_methodology: str | None) -> dict[str, Any]:
    method = str(valuation_methodology or "blended").strip().lower()
    if method not in _ALLOWED_VALUATION_METHODOLOGIES:
        method = "blended"
    policy["valuation_methodology"] = method

    allowed = set(policy.get("allowed_methods") or set(_ALL_VALUATION_METHODS))
    multipliers = dict(policy.get("weight_multipliers") or {})
    min_anchors = int(policy.get("min_anchors") or TARGET_GATE_MIN_ANCHORS)

    if method == "multiples":
        allowed &= {"sector_pe", "sector_ps", "sector_ev_ebitda_proxy", "earnings_yield"}
        multipliers.update({"sector_pe": 1.2, "sector_ps": 1.0, "sector_ev_ebitda_proxy": 1.1, "earnings_yield": 1.05})
        min_anchors = max(2, min_anchors)
    elif method == "cash_flow":
        allowed &= {"dcf_lite", "fcf_yield", "sector_ev_ebitda_proxy"}
        multipliers.update({"dcf_lite": 1.3, "fcf_yield": 1.1, "sector_ev_ebitda_proxy": 0.95})
        min_anchors = max(1, min_anchors - 1)
    elif method == "yield":
        allowed &= {"earnings_yield", "fcf_yield", "dcf_lite"}
        multipliers.update({"earnings_yield": 1.2, "fcf_yield": 1.2, "dcf_lite": 0.9})
        min_anchors = max(2, min_anchors)
    elif method == "conservative":
        allowed &= {"earnings_yield", "fcf_yield", "sector_pe", "sector_ev_ebitda_proxy"}
        multipliers.update({"earnings_yield": 1.2, "fcf_yield": 1.15, "sector_pe": 0.95, "dcf_lite": 0.75})
        min_anchors = max(2, min_anchors)

    if not allowed:
        allowed = set(_ALL_VALUATION_METHODS)

    policy["allowed_methods"] = allowed
    policy["weight_multipliers"] = multipliers
    policy["min_anchors"] = min_anchors
    return policy


def _valuation_policy_for_sector(sector: str | None, valuation_methodology: str | None = None) -> dict[str, Any]:
    s = (sector or "").strip().lower()
    policy = {
        "sector": (sector or "Unknown"),
        "allowed_methods": set(_ALL_VALUATION_METHODS),
        "weight_multipliers": {},
        "min_anchors": TARGET_GATE_MIN_ANCHORS,
    }
    if not s:
        return _apply_valuation_methodology_overlay(policy, valuation_methodology)

    if any(k in s for k in ("financial", "bank", "insurance", "capital markets", "asset management")):
        policy["allowed_methods"] = {"sector_pe", "sector_ps", "earnings_yield"}
        policy["weight_multipliers"] = {"sector_pe": 1.10, "sector_ps": 0.85, "earnings_yield": 1.20}
        policy["min_anchors"] = 2
        return _apply_valuation_methodology_overlay(policy, valuation_methodology)

    if "real estate" in s or "reit" in s:
        policy["allowed_methods"] = {"sector_ps", "sector_ev_ebitda_proxy", "fcf_yield"}
        policy["weight_multipliers"] = {
            "sector_ps": 0.85,
            "sector_ev_ebitda_proxy": 1.10,
            "fcf_yield": 1.05,
        }
        policy["min_anchors"] = 2
        return _apply_valuation_methodology_overlay(policy, valuation_methodology)

    if "utilities" in s:
        policy["allowed_methods"] = {"sector_pe", "earnings_yield", "dcf_lite", "fcf_yield"}
        policy["weight_multipliers"] = {"sector_pe": 0.90, "earnings_yield": 1.10, "dcf_lite": 1.15, "fcf_yield": 1.05}
        policy["min_anchors"] = 2
        return _apply_valuation_methodology_overlay(policy, valuation_methodology)

    if any(k in s for k in ("energy", "materials")):
        policy["allowed_methods"] = {"sector_ev_ebitda_proxy", "dcf_lite", "fcf_yield", "sector_pe", "earnings_yield"}
        policy["weight_multipliers"] = {
            "sector_ev_ebitda_proxy": 1.15,
            "dcf_lite": 1.10,
            "fcf_yield": 1.00,
            "sector_pe": 0.80,
            "earnings_yield": 0.85,
        }
        policy["min_anchors"] = 2
        return _apply_valuation_methodology_overlay(policy, valuation_methodology)

    return _apply_valuation_methodology_overlay(policy, valuation_methodology)


def _compute_scenarios(
    target_range: dict[str, Any],
    current_price: float | None,
    conviction: int,
    risk_band: str | None,
) -> dict[str, Any]:
    """Build bear/base/bull price scenarios from the existing target range."""
    if not target_range or not target_range.get("available"):
        return {}
    base_price = _safe_float(target_range.get("target_base"))
    low = _safe_float(target_range.get("target_low"))
    high = _safe_float(target_range.get("target_high"))
    if base_price is None or current_price is None or current_price <= 0:
        return {}

    anchors = sorted(x for x in (low, high) if x is not None)
    haircut = 0.85 if (risk_band or "").lower() in ("high", "very_high") else 0.90
    bear_price = round((anchors[0] if anchors else base_price) * haircut, 2)
    bull_price = round((anchors[-1] if anchors else base_price) * 1.05, 2)

    if conviction >= 70:
        weights: dict[str, float] = {"bear": 0.20, "base": 0.55, "bull": 0.25}
    elif conviction >= 50:
        weights = {"bear": 0.25, "base": 0.55, "bull": 0.20}
    else:
        weights = {"bear": 0.30, "base": 0.50, "bull": 0.20}

    def _ret(p: float) -> float:
        return round((p / current_price - 1) * 100, 1)

    ev_pct = round(
        sum(
            weights[k] * (p / current_price - 1)
            for k, p in [("bear", bear_price), ("base", base_price), ("bull", bull_price)]
        ) * 100,
        1,
    )

    return {
        "bear": {"price": bear_price, "return_pct": _ret(bear_price), "weight": weights["bear"], "trigger": None},
        "base": {"price": round(base_price, 2), "return_pct": _ret(base_price), "weight": weights["base"]},
        "bull": {"price": bull_price, "return_pct": _ret(bull_price), "weight": weights["bull"], "trigger": None},
        "expected_return_pct": ev_pct,
    }


def _compute_target_range(
    *,
    price_snapshot: dict[str, Any] | None,
    valuation: dict[str, Any],
    sector_medians: dict[str, float | None],
    facts_out: dict[str, Any] | None = None,
    sector: str | None = None,
    valuation_methodology: str | None = None,
    fwd_growth_pct: float | None = None,
    ticker: str | None = None,
) -> dict[str, Any]:
    if not TARGET_RANGE_ENABLED:
        return {"available": False, "reason": "disabled"}

    def _fallback_target(reason: str, *, vol_1y: float | None = None) -> dict[str, Any]:
        if not ANALYST_TARGET_ALLOW_FALLBACK or not price:
            return {"available": False, "reason": reason}
        max_dev_local = 0.20
        if vol_1y and vol_1y > 0:
            max_dev_local = _clamp(1.10 * vol_1y, 0.12, 0.45)
        low_local = price * (1.0 - max_dev_local)
        high_local = price * (1.0 + max_dev_local)
        return {
            "available": True,
            "target_low": low_local,
            "target_base": price,
            "target_high": high_local,
            "methods": ["fallback_price_band"],
            "confidence": 0.30,
            "flags": ["fallback_target_range"],
            "calibration": {
                "anchor_count": 0,
                "anchor_dispersion": None,
                "max_dev": max_dev_local,
                "band": max_dev_local,
            },
            "drivers": ["Fallback price-anchored target band due to limited valuation anchors."],
            "breaks": ["Recompute with fresh facts/evidence for decision-grade target range."],
            "fallback_reason": reason,
        }

    price = _safe_float((price_snapshot or {}).get("price"))
    market_cap = _safe_float(valuation.get("market_cap"))
    if not price:
        return {"available": False, "reason": "missing_price"}
    if not market_cap:
        return _fallback_target("missing_market_cap", vol_1y=_safe_float(valuation.get("vol_1y")))

    policy = _valuation_policy_for_sector(sector, valuation_methodology=valuation_methodology)
    allowed_methods = set(policy.get("allowed_methods") or set(_ALL_VALUATION_METHODS))
    method_weight_mul = policy.get("weight_multipliers") or {}
    min_anchors_req = int(policy.get("min_anchors") or TARGET_GATE_MIN_ANCHORS)

    anchors: list[tuple[str, float, float]] = []  # (method, target_price, weight)

    # Multiples anchors with sanity guardrails.
    pe_fwd = _safe_float(valuation.get("pe_fwd"))
    sector_pe = _safe_float(sector_medians.get("pe_fwd"))
    if pe_fwd and sector_pe and 2.0 <= pe_fwd <= 120.0 and 4.0 <= sector_pe <= 80.0:
        ratio = sector_pe / pe_fwd
        if 0.35 <= ratio <= 2.25:
            if "sector_pe" in allowed_methods:
                anchors.append(("sector_pe", price * ratio, 1.0 * float(method_weight_mul.get("sector_pe", 1.0))))

    ps_fwd = _safe_float(valuation.get("ps_fwd"))
    sector_ps = _safe_float(sector_medians.get("ps_fwd"))
    if ps_fwd and sector_ps and 0.2 <= ps_fwd <= 30.0 and 0.2 <= sector_ps <= 30.0:
        ratio = sector_ps / ps_fwd
        if 0.40 <= ratio <= 2.10:
            if "sector_ps" in allowed_methods:
                # Margin-adjust: high-margin companies justifiably trade at higher P/S.
                # If company P/S is 2x+ the sector median, reduce weight when margin
                # justifies the premium (net_income/revenue proxy from EPS/price × PE).
                ps_weight = 0.8
                if ps_fwd > sector_ps * 1.5:
                    # Company trades at significant P/S premium — likely high-margin.
                    # Reduce weight to prevent P/S from dominating the valuation.
                    ps_weight = 0.4
                anchors.append(("sector_ps", price * ratio, ps_weight * float(method_weight_mul.get("sector_ps", 1.0))))

    ev_ebitda = _safe_float(valuation.get("ev_ebitda"))
    sector_ev = _safe_float(sector_medians.get("ev_ebitda"))
    if ev_ebitda and sector_ev and 2.0 <= ev_ebitda <= 40.0 and 2.0 <= sector_ev <= 40.0:
        ratio = sector_ev / ev_ebitda
        if 0.45 <= ratio <= 1.85:
            # EV anchor is lower confidence because this is a per-share proxy.
            if "sector_ev_ebitda_proxy" in allowed_methods:
                anchors.append(
                    (
                        "sector_ev_ebitda_proxy",
                        price * ratio,
                        0.55 * float(method_weight_mul.get("sector_ev_ebitda_proxy", 1.0)),
                    )
                )

    # ── PEG ratio anchor (forward EPS growth from consensus) ──────────────
    # Fair PE = PEG_fair × growth_rate.  PEG_fair ~1.5 for quality growth stocks.
    # This is the primary growth-adjusted anchor — more reliable than trailing rev growth.
    fwd_eps_growth = _safe_float(valuation.get("fwd_eps_growth")) or _safe_float(fwd_growth_pct)
    if pe_fwd and fwd_eps_growth and fwd_eps_growth > 0.03 and pe_fwd > 0:
        peg = pe_fwd / (fwd_eps_growth * 100)  # fwd_eps_growth is decimal, PEG uses %
        # Fair PEG for quality growth stocks: 1.0-2.0 depending on quality
        fair_peg = 1.5
        fair_pe = fair_peg * (fwd_eps_growth * 100)
        peg_target = price * (fair_pe / pe_fwd)
        ratio = peg_target / price
        if 0.50 <= ratio <= 2.00:
            if "sector_pe" in allowed_methods:
                # Higher weight than sector_pe — growth-adjusted is more meaningful
                anchors.append(("peg_ratio", peg_target, 1.1 * float(method_weight_mul.get("sector_pe", 1.0))))

    # ── Growth-adjusted PE (sector-relative) ───────────────────────────────
    # Fallback if PEG can't fire: use trailing revenue growth vs peers.
    rev_growth = _safe_float(valuation.get("rev_cagr_3y"))
    sector_growth = _safe_float(sector_medians.get("median_rev_cagr_3y"))
    if pe_fwd and sector_pe and rev_growth and rev_growth > 0.05:
        growth_ref = max(sector_growth or 0.05, 0.05)
        growth_premium = min(rev_growth / growth_ref, 2.5)
        growth_adj_pe = sector_pe * growth_premium
        ratio = growth_adj_pe / pe_fwd
        if 0.50 <= ratio <= 2.00:
            if "sector_pe" in allowed_methods:
                anchors.append(("growth_adj_pe", price * ratio, 0.85 * float(method_weight_mul.get("sector_pe", 1.0))))

    # ── Self-relative PE anchor (mean reversion) ───────────────────────────
    # Compare current forward PE to the stock's own historical PE median.
    # If trading below own history → undervalued vs itself.
    hist_pe_median = _safe_float(valuation.get("historical_pe_median"))
    if pe_fwd and hist_pe_median and 3.0 <= hist_pe_median <= 100.0 and 2.0 <= pe_fwd <= 120.0:
        ratio = hist_pe_median / pe_fwd
        if 0.50 <= ratio <= 2.00:
            if "sector_pe" in allowed_methods:
                anchors.append(("self_relative_pe", price * ratio, 0.9 * float(method_weight_mul.get("sector_pe", 1.0))))

    # ── Consensus DCF anchor (professional-grade 5-year earnings model) ────
    # Uses FMP's 5-year consensus EPS trajectory + terminal value.
    # This is the gold-standard valuation method for growth stocks.
    consensus_eps_trajectory = valuation.get("consensus_eps_trajectory")  # list of (year, eps)
    if consensus_eps_trajectory and len(consensus_eps_trajectory) >= 2 and price and pe_fwd:
        try:
            # WACC: risk-free + beta × ERP
            beta = _safe_float(valuation.get("beta")) or 1.0
            risk_free = 0.045  # 10yr treasury
            erp = 0.05  # equity risk premium
            wacc = risk_free + beta * erp
            wacc = _clamp(wacc, 0.07, 0.15)

            # Discount each year's consensus EPS
            pv_earnings = 0.0
            last_eps = None
            for i, (year, eps) in enumerate(consensus_eps_trajectory):
                eps_f = _safe_float(eps)
                if eps_f and eps_f > 0:
                    pv_earnings += eps_f / ((1 + wacc) ** (i + 1))
                    last_eps = eps_f

            # Terminal value: last consensus EPS × terminal PE (industry median or 15x)
            if last_eps and last_eps > 0:
                terminal_pe = min(sector_pe or 18.0, 25.0)  # cap terminal PE at 25x
                terminal_pe = max(terminal_pe, 10.0)
                n_years = len(consensus_eps_trajectory)
                terminal_value = last_eps * terminal_pe / ((1 + wacc) ** n_years)
                intrinsic = pv_earnings + terminal_value

                if intrinsic > 0:
                    ratio = intrinsic / price
                    if 0.40 <= ratio <= 2.50:
                        if "dcf_lite" in allowed_methods or "sector_pe" in allowed_methods:
                            # Highest weight — this uses real analyst consensus, not heuristics
                            anchors.append(("consensus_dcf", intrinsic, 1.3 * float(method_weight_mul.get("dcf_lite", 1.0))))
        except Exception as _dcf_err:
            log.debug("consensus_dcf failed for %s: %s", ticker, _dcf_err)

    # Earnings yield anchor: fair value ratio = company_earnings_yield / sector_earnings_yield.
    earnings_yield = _safe_float(valuation.get("earnings_yield"))
    sector_earnings_yield = _safe_float(sector_medians.get("earnings_yield"))
    if earnings_yield and sector_earnings_yield and 0.0 < sector_earnings_yield <= 0.5:
        fair_cap_ratio = earnings_yield / sector_earnings_yield
        if 0.40 <= fair_cap_ratio <= 2.20:
            if "earnings_yield" in allowed_methods:
                anchors.append(
                    (
                        "earnings_yield",
                        price * fair_cap_ratio,
                        0.95 * float(method_weight_mul.get("earnings_yield", 1.0)),
                    )
                )

    # FCF yield anchor: fair value ratio = company_yield / sector_yield
    fcf_yield = _safe_float(valuation.get("fcf_yield"))
    sector_fcf_yield = _safe_float(sector_medians.get("fcf_yield"))
    if fcf_yield and sector_fcf_yield and 0.0 < sector_fcf_yield <= 0.25:
        fair_cap_ratio = fcf_yield / sector_fcf_yield
        if 0.40 <= fair_cap_ratio <= 2.00:
            if "fcf_yield" in allowed_methods:
                anchors.append(("fcf_yield", price * fair_cap_ratio, 0.9 * float(method_weight_mul.get("fcf_yield", 1.0))))

    # DCF-lite using normalized FCF and volatility-aware discounting.
    normalized_fcf, dcf_growth_base = _normalized_fcf_and_growth(valuation, facts_out, fwd_growth_pct=fwd_growth_pct)
    base_from_dcf = None
    low_from_dcf = None
    high_from_dcf = None
    dcf_assumptions: dict[str, Any] | None = None
    if normalized_fcf and normalized_fcf > 0 and market_cap and market_cap > 0:
        growth_base = dcf_growth_base if dcf_growth_base is not None else 0.02
        growth_low = _clamp(growth_base - 0.03, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)
        growth_high = _clamp(growth_base + 0.03, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)
        discount_rate = _discount_rate_from_vol(_safe_float(valuation.get("vol_1y")))
        years = max(3, TARGET_DCF_YEARS)

        base_cap, base_tg = _dcf_cap_two_stage(
            fcf0=normalized_fcf,
            growth_start=growth_base,
            growth_end=max(0.0, growth_base * 0.6),
            discount_rate=discount_rate,
            years=years,
        )
        low_cap, _ = _dcf_cap_two_stage(
            fcf0=normalized_fcf,
            growth_start=growth_low,
            growth_end=max(0.0, growth_low * 0.6),
            discount_rate=discount_rate + 0.01,
            years=years,
        )
        high_cap, _ = _dcf_cap_two_stage(
            fcf0=normalized_fcf,
            growth_start=growth_high,
            growth_end=max(0.0, growth_high * 0.6),
            discount_rate=max(0.08, discount_rate - 0.01),
            years=years,
        )
        base_from_dcf = price * (base_cap / market_cap)
        low_from_dcf = price * (low_cap / market_cap)
        high_from_dcf = price * (high_cap / market_cap)
        dcf_assumptions = {
            "normalized_earnings": _safe_float(valuation.get("normalized_earnings")),
            "normalized_fcf": normalized_fcf,
            "growth_base": growth_base,
            "growth_low": growth_low,
            "growth_high": growth_high,
            "discount_rate": discount_rate,
            "years": years,
            "dcf_summary": {
                "normalized_fcf": normalized_fcf,
                "growth_phase1_pct": round(growth_base * 100, 1),
                "growth_terminal_pct": round(base_tg * 100, 1),
                "discount_rate_pct": round(discount_rate * 100, 1),
                "years_phase1": years,
                "ev_implied": round(base_cap, 0),
            },
        }
        # Keep DCF-lite bounded to avoid unstable blowups.
        if 0.55 <= (base_cap / market_cap) <= 1.85:
            if "dcf_lite" in allowed_methods:
                anchors.append(("dcf_lite", base_from_dcf, 0.85 * float(method_weight_mul.get("dcf_lite", 1.0))))

    # Peer regression anchor (Phase 2B) — additive, guarded by env var.
    if ANALYST_COMPS_ENABLED and ticker:
        try:
            from .comps_engine import fetch_comps
            comps = fetch_comps(ticker)
            if comps:
                reg_implied = _safe_float(comps.get("regression_implied_value"))
                reg_r2 = _safe_float(comps.get("regression_r2")) or 0.0
                if reg_implied and reg_implied > 0 and price > 0:
                    ratio = reg_implied / price
                    if 0.35 <= ratio <= 2.50:
                        confidence = min(0.7, 0.4 + reg_r2 * 0.5)
                        anchors.append(("peer_regression", reg_implied, confidence))
        except Exception as _comps_err:
            log.warning("comps anchor failed for %s: %s", ticker, _comps_err)

    if not anchors:
        fallback = _fallback_target("no_allowed_anchor_for_sector", vol_1y=_safe_float(valuation.get("vol_1y")))
        if fallback.get("available"):
            fallback["sector_policy"] = {
                "sector": policy.get("sector"),
                "allowed_methods": sorted(allowed_methods),
                "min_anchors": min_anchors_req,
            }
            return fallback
        return {
            "available": False,
            "reason": "no_allowed_anchor_for_sector",
            "sector_policy": {
                "sector": policy.get("sector"),
                "allowed_methods": sorted(allowed_methods),
                "min_anchors": min_anchors_req,
            },
        }

    weighted_sum = 0.0
    total_w = 0.0
    anchor_vals: list[float] = []
    methods: list[str] = []
    for method, val, w in anchors:
        if val <= 0:
            continue
        weighted_sum += val * w
        total_w += w
        anchor_vals.append(val)
        methods.append(method)
    if not anchor_vals or total_w <= 0:
        return _fallback_target("no_valid_anchor_values", vol_1y=_safe_float(valuation.get("vol_1y")))

    raw_base = weighted_sum / total_w
    base = raw_base
    dispersion = (max(anchor_vals) / min(anchor_vals) - 1.0) if len(anchor_vals) > 1 and min(anchor_vals) > 0 else 0.0

    # Volatility-aware cap on base/interval.
    vol_1y = _safe_float(valuation.get("vol_1y"))
    max_dev = 0.35
    if vol_1y and vol_1y > 0:
        max_dev = _clamp(1.25 * vol_1y, 0.20, 0.80)
    cap_low = price * (1.0 - max_dev)
    cap_high = price * (1.0 + max_dev)

    cap_flag = False
    if base < cap_low or base > cap_high:
        base = _clamp(base, cap_low, cap_high)
        cap_flag = True

    band = max(0.12, min(0.30, 0.55 * max_dev))
    low = base * (1.0 - band)
    high = base * (1.0 + band)

    if low_from_dcf and high_from_dcf:
        low = min(low, low_from_dcf)
        high = max(high, high_from_dcf)

    low = _clamp(low, cap_low, cap_high)
    high = _clamp(high, cap_low, cap_high)
    if low > high:
        low, high = high, low

    if dispersion > 1.0:
        cap_flag = True

    conf = 0.45 + min(0.20, 0.05 * len(methods))
    if dispersion > 1.0:
        conf -= 0.12
    elif dispersion > 0.6:
        conf -= 0.06
    if len(methods) == 1:
        conf = min(conf, 0.45)
    conf = _clamp(conf, 0.30, 0.75)

    implied_upside_raw = (raw_base / price) - 1.0 if price and raw_base else None
    implied_upside = (base / price) - 1.0 if price and base else None

    gate_fail_reason: str | None = None
    # Scale dispersion threshold by anchor count: more anchors naturally disagree more.
    # 2 anchors: 0.9, 3: 1.1, 4: 1.3, 5+: 1.5
    _disp_threshold = TARGET_GATE_MAX_DISPERSION + max(0, (len(methods) - 2)) * 0.2
    if dispersion > _disp_threshold:
        gate_fail_reason = "high_anchor_disagreement"
    elif len(methods) < min_anchors_req and conf < TARGET_GATE_MIN_SINGLE_ANCHOR_CONF:
        gate_fail_reason = "insufficient_anchors"
    elif implied_upside_raw is not None and abs(implied_upside_raw) > max_dev:
        # Soft gate: use the capped target with reduced confidence instead of rejecting
        conf = _clamp(conf - 0.15, 0.25, 0.50)
        cap_flag = True
        log.info(
            "vol_cap soft gate: raw_move=%.3f max_dev=%.3f → using capped target (conf=%.2f)",
            implied_upside_raw, max_dev, conf,
        )

    if gate_fail_reason:
        gate_class = "uncertainty" if gate_fail_reason in TARGET_UNCERTAINTY_REASONS else "hard_fail"
        uncertainty_controls = None
        if gate_class == "uncertainty":
            uncertainty_controls = [
                "Treat as watchlist until anchor dispersion narrows.",
                "Use smaller sizing until valuation confidence improves.",
                "Re-underwrite after the next catalyst or filing update.",
            ]
        return {
            "available": False,
            "reason": gate_fail_reason,
            "gate_class": gate_class,
            "methods": methods,
            "confidence": _clamp(conf, 0.25, 0.45),
            "calibration": {
                "anchor_count": len(methods),
                "anchor_dispersion": dispersion,
                "max_dev": max_dev,
                "band": band,
                "implied_upside_raw": implied_upside_raw,
                "implied_upside_capped": implied_upside,
            },
            # Per-method anchors even on failure — useful for quant briefing
            "anchors_detail": [
                {"method": m, "target": round(t, 2), "weight": round(w, 3)}
                for m, t, w in anchors
            ] if anchors else [],
            "dispersion_pct": round(dispersion, 4) if dispersion else None,
            "sector_policy": {
                "sector": policy.get("sector"),
                "allowed_methods": sorted(allowed_methods),
                "min_anchors": min_anchors_req,
            },
            "uncertainty_controls": uncertainty_controls,
        }

    return {
        "available": True,
        "target_low": low,
        "target_base": base,
        "target_high": high,
        "methods": methods,
        "confidence": conf,
        "flags": ["capped_by_volatility"] if cap_flag else [],
        "calibration": {
            "anchor_count": len(methods),
            "anchor_dispersion": dispersion,
            "max_dev": max_dev,
            "band": band,
        },
        # Per-method valuation anchors for quant briefing / LLM reasoning
        "anchors_detail": [
            {"method": m, "target": round(t, 2), "weight": round(w, 3)}
            for m, t, w in anchors
        ],
        "dispersion_pct": round(dispersion, 4) if dispersion else None,
        "sector_policy": {
            "sector": policy.get("sector"),
            "allowed_methods": sorted(allowed_methods),
            "min_anchors": min_anchors_req,
        },
        "drivers": [
            "Sector-relative multiple anchors",
            "Normalized-FCF DCF-lite with volatility-aware discounting",
            "Volatility-capped target band",
        ],
        "breaks": [
            "Earnings/FCF revisions vs assumptions",
            "Sector multiple compression",
        ],
        "assumptions": dcf_assumptions,
    }


def _valuation_gap_label(upside_pct: float | None) -> tuple[str, float]:
    if upside_pct is None:
        return ("unknown", 0.3)
    if upside_pct >= 0.15:
        return ("undervalued", 0.6)
    if upside_pct <= -0.15:
        return ("overvalued", 0.6)
    return ("fair", 0.5)


def _apply_valuation_view_guard(view: str, upside_pct: float | None) -> tuple[str, str | None]:
    """
    Guardrail to keep analyst stance consistent with valuation signal.
    """
    if upside_pct is None:
        return (view, None)
    try:
        up = float(upside_pct)
    except Exception:
        return (view, None)

    current = (view or "").upper()
    if up <= -0.15 and current != "NEGATIVE":
        return ("NEGATIVE", "valuation_guard_overvalued")
    if up < 0.0 and current == "POSITIVE":
        return ("NEUTRAL", "valuation_guard_negative_upside")
    if up >= 0.15 and current == "NEGATIVE":
        return ("NEUTRAL", "valuation_guard_undervalued")
    return (view, None)


def _compute_penalties(
    *,
    merged_signals: dict[str, Any] | None,
    evidence_count: int,
    facts_out: dict[str, Any] | None,
    price_sanity: str,
    risk_band: str | None,
    net_debt_ebitda: float | None,
) -> dict[str, Any]:
    penalties: dict[str, Any] = {}

    conflicts = (merged_signals or {}).get("_conflicts") if isinstance(merged_signals, dict) else None
    conflict_count = len(conflicts) if isinstance(conflicts, dict) else 0
    penalties["model_disagreement"] = min(10.0, 3.0 * conflict_count)

    facts_avail = (facts_out or {}).get("availability") if isinstance(facts_out, dict) else {}
    points = 0
    if isinstance(facts_avail, dict):
        points = int(facts_avail.get("revenue_points") or 0) + int(facts_avail.get("profit_points") or 0)
    data_penalty = 0.0
    if evidence_count < MIN_EVIDENCE_DOCS + 1:
        data_penalty += 6.0
    if points < (ANALYST_FACTS_MIN_POINTS * 2):
        data_penalty += 4.0
    if price_sanity != "ok":
        data_penalty += 6.0
    penalties["data_sufficiency"] = data_penalty

    risk_penalty = 0.0
    if risk_band and str(risk_band).lower() in ("high", "very_high"):
        risk_penalty = 6.0
    if net_debt_ebitda and net_debt_ebitda >= 3.0:
        risk_penalty += 4.0
    penalties["risk_band"] = risk_penalty

    penalties["total"] = penalties["model_disagreement"] + penalties["data_sufficiency"] + penalties["risk_band"]
    return penalties


def _build_why_now(
    *,
    price_snapshot: dict[str, Any] | None,
    target_range: dict[str, Any] | None,
    catalysts: list[str] | None,
) -> str:
    parts: list[str] = []
    price = _safe_float((price_snapshot or {}).get("price"))
    asof_ts = str((price_snapshot or {}).get("asof_ts") or "")
    asof_day = asof_ts[:10] if len(asof_ts) >= 10 else asof_ts
    if target_range and target_range.get("available") and target_range.get("target_base") and price:
        base = _safe_float(target_range.get("target_base"))
        if base is not None:
            upside = ((base / price) - 1.0) if price > 0 else None
            if upside is not None:
                parts.append(f"Base-case valuation implies {upside * 100.0:.1f}% potential from current price.")
            else:
                parts.append("Base-case valuation signal is available.")
    elif target_range and not target_range.get("available"):
        reason = str(target_range.get("reason") or "").strip()
        if reason:
            parts.append(f"Valuation signal is gated ({reason.replace('_', ' ')}).")
    if price is not None and asof_day:
        parts.append(f"Latest observed price: ${price:.2f} ({asof_day}).")
    if catalysts:
        clean = [c.strip() for c in catalysts if isinstance(c, str) and c.strip()]
        if clean:
            parts.append("Catalysts: " + "; ".join(clean[:2]) + ".")
    return " ".join(parts).strip()


def _consensus_comparison(view: str | None, consensus: dict[str, Any] | None) -> dict[str, Any] | None:
    if not consensus or not isinstance(consensus, dict):
        return None
    model = (view or "").upper()
    street = (consensus.get("rating") or "").upper()
    if not model or not street:
        return {"model_view": model or None, "street_view": street or None, "agreement": "unknown"}
    if model == street:
        agreement = "agree"
    else:
        agreement = "disagree"
    return {"model_view": model, "street_view": street, "agreement": agreement}


def _build_rank_reason(
    merged_signals: dict[str, Any] | None,
    valuation_gap_label: str,
    penalties: dict[str, Any] | None,
) -> str:
    merged_signals = merged_signals or {}
    positives: list[str] = []
    for key, label in (
        ("revenue_trend", "Revenue trend"),
        ("profitability_fcf", "Profitability/FCF"),
        ("balance_sheet", "Balance sheet"),
        ("guidance_outlook", "Guidance"),
    ):
        sig = merged_signals.get(key) if isinstance(merged_signals.get(key), dict) else {}
        if str(sig.get("label") or "").lower() in ("improving", "strong", "positive"):
            positives.append(label)

    if valuation_gap_label and valuation_gap_label != "unknown":
        positives.append(f"Valuation: {valuation_gap_label}")

    penalty_total = float((penalties or {}).get("total") or 0.0)
    base = " | ".join(positives[:3]) if positives else "Mixed signals"
    if penalty_total >= 8.0:
        base += " (penalized for data/consistency)"
    return base


def _score_quality_component(merged_signals: dict[str, Any] | None) -> float:
    score, _, _ = _score_from_signals(merged_signals or {}, red_flags=None)
    return _clamp(score, 0.0, 100.0)


def _score_valuation_component(
    *,
    upside_pct: float | None,
    target_range: dict[str, Any] | None,
    target_reason: str | None = None,
) -> float:
    if not (target_range or {}).get("available"):
        if (target_reason or "") in TARGET_UNCERTAINTY_REASONS:
            # Uncertain target is not automatically a bad valuation signal.
            return 50.0
        return 40.0
    up = _safe_pct(upside_pct)
    if up is None:
        return 40.0
    # Map upside to [0,100], centered around 0.
    raw = 50.0 + 180.0 * up
    return _clamp(raw, 0.0, 100.0)


def _score_risk_component(
    *,
    risk_band: str | None,
    net_debt_ebitda: float | None,
    price_signals: dict[str, Any] | None,
    merged_signals: dict[str, Any] | None = None,
) -> float:
    score = 65.0
    rb = str(risk_band or "").lower()
    if rb in ("high", "very_high"):
        score -= 25.0
    elif rb == "medium":
        score -= 10.0

    nde = _safe_float(net_debt_ebitda)
    if nde is not None:
        if nde >= 5.0:
            score -= 25.0
        elif nde >= 3.0:
            score -= 15.0
        elif nde >= 2.0:
            score -= 8.0

    vol = _safe_float((price_signals or {}).get("vol_1y"))
    if vol is not None:
        if vol >= 0.70:
            score -= 18.0
        elif vol >= 0.50:
            score -= 12.0
        elif vol >= 0.35:
            score -= 6.0

    # Financial quality signals: CFO/NI accrual and interest coverage
    _ms = merged_signals or {}
    _accrual = str((_ms.get("earnings_accrual_signal") or {}).get("label") or "")
    if _accrual == "low_quality":
        score -= 10.0   # CFO/NI < 0.5 — real financial risk

    _ic = str((_ms.get("interest_coverage_signal") or {}).get("label") or "")
    score += {"negative": -15.0, "tight": -8.0, "adequate": 0.0, "safe": 0.0}.get(_ic, 0.0)

    return _clamp(score, 0.0, 100.0)


def _score_data_quality(
    *,
    evidence_count: int,
    evidence_quote_count: int = 0,
    facts_out: dict[str, Any] | None,
    price_sanity: str | None,
    target_range: dict[str, Any] | None,
    fetch_errors: list[str] | None,
) -> dict[str, Any]:
    reasons: list[str] = []
    score = 100.0

    if evidence_count < max(2, MIN_EVIDENCE_DOCS):
        score -= 20.0
        reasons.append("low_evidence_coverage")
    if evidence_quote_count <= 0:
        score -= 8.0
        reasons.append("no_evidence_quotes")
    elif evidence_quote_count == 1:
        score -= 3.0
        reasons.append("thin_evidence_quotes")

    avail = (facts_out or {}).get("availability") if isinstance(facts_out, dict) else {}
    rev_pts = int((avail or {}).get("revenue_points") or 0)
    prof_pts = int((avail or {}).get("profit_points") or 0)
    fcf_pts = int((avail or {}).get("fcf_points") or 0)
    if rev_pts < ANALYST_FACTS_MIN_POINTS:
        score -= 10.0
        reasons.append("few_revenue_points")
    if prof_pts < ANALYST_FACTS_MIN_POINTS:
        score -= 10.0
        reasons.append("few_profit_points")
    if fcf_pts < max(1, ANALYST_FACTS_MIN_POINTS - 1):
        score -= 8.0
        reasons.append("few_fcf_points")

    if (price_sanity or "unknown") != "ok":
        score -= 20.0
        reasons.append("price_not_fresh")

    if not (target_range or {}).get("available"):
        target_reason = (target_range or {}).get("reason")
        if target_reason in TARGET_UNCERTAINTY_REASONS:
            score -= 3.0
            reasons.append("target_uncertain")
        else:
            score -= 8.0
            reasons.append("target_unavailable")

    if fetch_errors:
        score -= min(20.0, 6.0 * len(fetch_errors))
        reasons.append("provider_fetch_errors")

    score = _clamp(score, 0.0, 100.0)
    if score >= 80:
        grade = "high"
    elif score >= 60:
        grade = "medium"
    else:
        grade = "low"
    return {"score_0_100": score, "grade": grade, "reasons": reasons}


def _load_quant_baseline(symbol: str, region: str = "us") -> dict[str, Any] | None:
    """Load latest universe_scores row for blending with analyst composite."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT upside_pct, score_composite, score_valuation, score_quality,
                       score_risk, view, conviction, confidence
                FROM universe_scores
                WHERE symbol = :sym AND region = :reg
                ORDER BY run_ts DESC LIMIT 1
            """), {"sym": symbol, "reg": region}).fetchone()
            return dict(row._mapping) if row else None
    except Exception as e:
        log.warning("_load_quant_baseline(%s) failed: %s", symbol, e)
        return None


def _compute_composite_score(
    *,
    quality_score: float,
    valuation_score: float,
    risk_score: float,
    penalties: dict[str, Any] | None,
    data_quality_score: float,
    quant_baseline: dict[str, Any] | None = None,
) -> float:
    analyst_score = (
        COMPOSITE_W_QUALITY * float(quality_score)
        + COMPOSITE_W_VALUATION * float(valuation_score)
        + COMPOSITE_W_RISK * float(risk_score)
    )
    analyst_score -= float((penalties or {}).get("total") or 0.0)
    if data_quality_score < 60.0:
        analyst_score -= (60.0 - data_quality_score) * 0.25
    analyst_score = _clamp(analyst_score, 0.0, 100.0)

    # Blend with quantitative baseline when available
    if quant_baseline and ANALYST_QUANT_BLEND_WEIGHT > 0:
        qc = _safe_float(quant_baseline.get("score_composite"))
        if qc is not None:
            w = ANALYST_QUANT_BLEND_WEIGHT
            return _clamp((1.0 - w) * analyst_score + w * qc, 0.0, 100.0)

    return analyst_score


def _final_action_from_components(
    *,
    composite_score: float,
    upside_pct: float | None,
    target_available: bool,
    data_quality_grade: str,
    target_reason: str | None = None,
) -> tuple[str, str | None]:
    # Conservative gates for credibility.
    if data_quality_grade == "low":
        return ("NEUTRAL", "data_quality_low")

    v2 = ANALYST_VIEW_THRESHOLDS_V2

    if not target_available:
        if (target_reason or "") in TARGET_UNCERTAINTY_REASONS:
            if composite_score < 40.0:
                return ("NEGATIVE", "uncertain_valuation_low_composite")
            return ("NEUTRAL", "uncertain_valuation_watchlist")
        # V2: allow POSITIVE even without target range if composite is very high
        if v2 and composite_score >= 68.0:
            return ("POSITIVE", "high_composite_no_target")
        if composite_score >= 68.0:
            return ("NEUTRAL", "no_target_range")
        neg_thresh = 48.0 if v2 else 45.0
        if composite_score < neg_thresh:
            return ("NEGATIVE", "no_target_range_low_score")
        return ("NEUTRAL", "no_target_range")

    up = _safe_pct(upside_pct)
    if up is None:
        return ("NEUTRAL", "missing_upside")
    if up <= -0.10:
        return ("NEGATIVE", "negative_upside_gate")

    if v2:
        # V2 thresholds: wider POSITIVE/NEGATIVE bands (~40-50% non-NEUTRAL)
        # POSITIVE: upside >= 5% AND composite >= 50, OR composite >= 60 AND upside >= 2%
        if up >= 0.05 and composite_score >= 50.0:
            return ("POSITIVE", None)
        if composite_score >= 60.0 and up >= 0.02:
            return ("POSITIVE", None)
        # Slightly negative upside: use composite to decide instead of auto-NEUTRAL
        if up < 0.0:
            if composite_score < 48.0:
                return ("NEGATIVE", "negative_upside_low_composite")
            return ("NEUTRAL", "slightly_negative_upside")
        if composite_score < 48.0:
            return ("NEGATIVE", "low_composite")
        return ("NEUTRAL", None)

    # V1 (legacy) thresholds
    if up < 0.0:
        return ("NEUTRAL", "slightly_negative_upside")
    if up >= 0.10 and composite_score >= 55.0:
        return ("POSITIVE", None)
    if composite_score >= 65.0 and up >= 0.05:
        return ("POSITIVE", None)
    if composite_score < 45.0:
        return ("NEGATIVE", "low_composite")
    return ("NEUTRAL", None)


def _merge_signals(
    llm_signals: dict[str, Any] | None,
    facts_signals: dict[str, Any] | None,
) -> dict[str, Any]:
    """
    Merge signals with priority tuned for your dual-channel setup:

    Rules:
      1) If LLM label is missing/unknown -> use facts (if present).
      2) If both exist and AGREE -> keep label, confidence = max(llm, facts) (capped).
      3) If both exist and CONFLICT:
         - For quantitative keys (revenue_trend, profitability_fcf), prefer FACTS when facts_conf is strong.
         - Otherwise keep LLM but downweight confidence and record conflict.
    """
    llm_signals = llm_signals if isinstance(llm_signals, dict) else {}
    facts_signals = facts_signals if isinstance(facts_signals, dict) else {}

    out: dict[str, Any] = {}
    conflicts: dict[str, Any] = {}

    QUANT_KEYS = {"revenue_trend", "profitability_fcf"}
    # "Strong enough to override" threshold for deterministic facts
    FACTS_OVERRIDE_CONF = 0.60
    # If we keep LLM in a conflict, cap it a bit harder
    LLM_CONFLICT_CAP = 0.80

    def _norm_label(x: Any) -> str | None:
        if not x:
            return None
        s = str(x).strip().lower()
        return s or None

    for k in ("revenue_trend", "profitability_fcf", "balance_sheet", "guidance_outlook"):
        l = llm_signals.get(k) if isinstance(llm_signals.get(k), dict) else {}
        f = facts_signals.get(k) if isinstance(facts_signals.get(k), dict) else {}

        l_label_raw = l.get("label")
        f_label_raw = f.get("label")

        l_label = _norm_label(l_label_raw)
        f_label = _norm_label(f_label_raw)

        l_conf = _safe_float(l.get("confidence")) or 0.0
        f_conf = _safe_float(f.get("confidence")) or 0.0

        l_unknown = (not l_label) or (l_label == "unknown")
        f_unknown = (not f_label) or (f_label == "unknown")

        # 1) LLM missing/unknown -> use facts if available
        if l_unknown:
            if not f_unknown:
                out[k] = {"label": f_label_raw, "confidence": min(0.9, max(f_conf, 0.4))}
            elif not l_unknown:
                out[k] = {"label": l_label_raw, "confidence": min(0.9, max(l_conf, 0.3))}
            else:
                # both unknown/missing -> omit or set unknown (your choice)
                out[k] = {"label": "unknown", "confidence": 0.3}
            continue

        # LLM has a non-unknown label
        if f_unknown:
            out[k] = {"label": l_label_raw, "confidence": min(0.9, max(l_conf, 0.35))}
            continue

        # 2) Both present and non-unknown
        if l_label == f_label:
            out[k] = {"label": l_label_raw, "confidence": min(0.9, max(l_conf, f_conf, 0.35))}
            continue

        # 3) Conflict
        conflicts[k] = {
            "llm": {"label": l_label_raw, "confidence": l_conf},
            "facts": {"label": f_label_raw, "confidence": f_conf},
        }

        # Prefer FACTS for quantitative keys when facts confidence is strong
        if k in QUANT_KEYS and f_conf >= FACTS_OVERRIDE_CONF:
            # Use facts label; confidence leans facts, but still bounded
            out[k] = {"label": f_label_raw, "confidence": min(0.9, max(f_conf, 0.45))}
        else:
            # Keep LLM label but downweight confidence
            out_conf = min(LLM_CONFLICT_CAP, max(0.25, l_conf - 0.15))
            out[k] = {"label": l_label_raw, "confidence": out_conf}

    if conflicts:
        out["_conflicts"] = conflicts
    return out



def _make_checklist_base(evidence: list[dict[str, Any]], facts_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "min_evidence": len(evidence) >= MIN_EVIDENCE_DOCS,
        "evidence_chunk_count": len(evidence),
        "facts_enabled": bool(ANALYST_FACTS_ENABLED),
        "facts_meta": _json_safe(facts_meta) if facts_meta else None,
        "revenue_trend": None,
        "profitability_or_fcf": None,
        "balance_sheet_risk": None,
        "guidance_outlook": None,
    }


def _extract_json_from_text(s: str) -> dict[str, Any] | None:
    if not s:
        return None
    s = s.strip()

    m = re.search(r"```json\s*(\{.*?\})\s*```", s, flags=re.DOTALL | re.IGNORECASE)
    if m:
        try:
            return json.loads(m.group(1))
        except Exception:
            pass

    m2 = re.search(r"(\{.*\})", s, flags=re.DOTALL)
    if m2:
        blob = m2.group(1)
        try:
            return json.loads(blob)
        except Exception:
            return None

    return None


def _signal_to_val(label: str | None, mapping: dict[str, int]) -> int:
    if not label:
        return 0
    return mapping.get(str(label).strip().lower(), 0)


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _score_from_signals(signals: dict[str, Any], red_flags: list[str] | None) -> tuple[float, float, str]:
    rev_map = {"improving": 1, "flat": 0, "deteriorating": -1, "unknown": 0}
    prof_map = {"improving": 1, "flat": 0, "deteriorating": -1, "unknown": 0}
    bs_map = {"strong": 1, "ok": 0, "risky": -1, "unknown": 0}
    g_map = {"positive": 1, "mixed": 0, "negative": -1, "unknown": 0}

    def get_sig(k: str) -> dict[str, Any]:
        v = signals.get(k) if isinstance(signals, dict) else None
        return v if isinstance(v, dict) else {}

    r = _signal_to_val(get_sig("revenue_trend").get("label"), rev_map)
    p = _signal_to_val(get_sig("profitability_fcf").get("label"), prof_map)
    b = _signal_to_val(get_sig("balance_sheet").get("label"), bs_map)
    g = _signal_to_val(get_sig("guidance_outlook").get("label"), g_map)

    rf = 0
    if isinstance(red_flags, list):
        rf = min(3, sum(1 for x in red_flags if isinstance(x, str) and x.strip()))

    score = 50.0 + 12.0 * r + 12.0 * p + 10.0 * b + 10.0 * g - 8.0 * float(rf)
    cg = get_sig("competitive_growth")
    cg_label = str(cg.get("label") or "unknown").strip().lower() if cg else "unknown"
    score += {"outperforming": 10.0, "inline": 0.0, "lagging": -10.0}.get(cg_label, 0.0)
    eq = get_sig("estimate_revision_signal")
    eq_label = str(eq.get("label") or "unknown").strip().lower() if eq else "unknown"
    score += {"strongly_improving": 10.0, "improving": 8.0, "flat": 0.0, "deteriorating": -8.0}.get(eq_label, 0.0)
    # Forward EPS growth estimate
    fe = get_sig("forward_estimate_signal")
    fe_label = str(fe.get("label") or "unknown").strip().lower() if fe else "unknown"
    score += {"strong_growth": 8.0, "moderate_growth": 4.0, "flat": 0.0, "declining": -6.0}.get(fe_label, 0.0)
    # Earnings accrual quality (CFO / NI ratio)
    accrual = get_sig("earnings_accrual_signal")
    accrual_label = str(accrual.get("label") or "unknown").strip().lower() if accrual else "unknown"
    score += {"high_quality": 6.0, "normal": 0.0, "low_quality": -6.0}.get(accrual_label, 0.0)
    # Interest coverage
    ic = get_sig("interest_coverage_signal")
    ic_label = str(ic.get("label") or "unknown").strip().lower() if ic else "unknown"
    score += {"safe": 4.0, "adequate": 0.0, "tight": -8.0, "negative": -12.0}.get(ic_label, 0.0)
    # Price momentum (3-month)
    mom = get_sig("price_momentum_signal")
    mom_label = str(mom.get("label") or "unknown").strip().lower() if mom else "unknown"
    score += {"strong": 4.0, "positive": 2.0, "neutral": 0.0, "weak": -2.0, "negative": -4.0}.get(mom_label, 0.0)
    # MA crossover bonus (golden/death cross)
    ma_cross = str((mom or {}).get("ma_cross") or "neutral").strip().lower()
    if ma_cross == "golden_cross":
        score += 3.0
    elif ma_cross == "death_cross":
        score -= 3.0
    # RSI(14) regime: overbought = near-term headwind; oversold = potential setup
    _rsi = (mom or {}).get("rsi_14")
    try:
        _rsi_f = float(_rsi) if _rsi is not None else None
    except (TypeError, ValueError):
        _rsi_f = None
    if _rsi_f is not None:
        if _rsi_f < 30:
            score += 3.0   # deeply oversold — contrarian setup
        elif _rsi_f < 40:
            score += 1.5   # mildly oversold
        elif _rsi_f > 70:
            score -= 3.0   # overbought — near-term headwind
        elif _rsi_f > 60:
            score -= 1.0   # mildly extended
    # Working capital quality
    wc = get_sig("working_capital_signal")
    wc_label = str(wc.get("label") or "unknown").strip().lower() if wc else "unknown"
    score += {"improving": 5.0, "stable": 0.0, "deteriorating": -5.0}.get(wc_label, 0.0)
    # Analyst upgrade/downgrade signal (hard data from Finnhub)
    ud = get_sig("analyst_revision_signal")
    ud_label = str(ud.get("label") or "neutral").strip().lower() if ud else "neutral"
    score += {"strong_positive": 8.0, "positive": 4.0, "neutral": 0.0,
              "negative": -4.0, "strong_negative": -8.0}.get(ud_label, 0.0)
    # Insider sentiment (MSPR)
    ins = get_sig("insider_sentiment_signal")
    ins_label = str(ins.get("label") or "neutral").strip().lower() if ins else "neutral"
    score += {"buying": 5.0, "neutral": 0.0, "selling": -4.0}.get(ins_label, 0.0)
    # Short interest signal
    si = get_sig("short_interest_signal")
    si_label = str(si.get("label") or "neutral").strip().lower() if si else "neutral"
    score += {"bullish": 3.0, "neutral": 0.0, "bearish": -6.0}.get(si_label, 0.0)
    # Options flow (Polygon: unusual call/put premium direction)
    of = get_sig("options_flow_signal")
    of_label = str(of.get("label") or "neutral").strip().lower() if of else "neutral"
    score += {"bullish_flow": 6.0, "neutral": 0.0, "bearish_flow": -5.0}.get(of_label, 0.0)
    # News sentiment (Polygon: aggregate article sentiment last 14 days)
    ns = get_sig("news_sentiment_signal")
    ns_label = str(ns.get("label") or "neutral").strip().lower() if ns else "neutral"
    score += {"positive_news": 4.0, "neutral": 0.0, "negative_news": -4.0}.get(ns_label, 0.0)
    # Sector-relative momentum (stock 3m vs sector ETF 3m)
    sm = get_sig("sector_momentum_signal")
    sm_label = str(sm.get("label") or "unknown").strip().lower() if sm else "unknown"
    score += {"outperforming": 4.0, "inline": 0.0, "underperforming": -4.0}.get(sm_label, 0.0)
    # Sell-side consensus (Finnhub analyst recommendation aggregate)
    ssc = get_sig("sell_side_consensus_signal")
    ssc_label = str(ssc.get("label") or "unavailable").strip().lower() if ssc else "unavailable"
    score += {"strong_buy": 6.0, "buy": 4.0, "hold": 0.0,
              "sell": -4.0, "strong_sell": -6.0}.get(ssc_label, 0.0)
    # Beat acceleration (recent 2Q vs prior 2Q surprise avg — leading earnings indicator)
    ba = get_sig("beat_acceleration_signal")
    ba_label = str(ba.get("label") or "unknown").strip().lower() if ba else "unknown"
    score += {"accelerating": 5.0, "mild_acceleration": 2.0, "stable": 0.0,
              "mild_deceleration": -2.0, "decelerating": -5.0}.get(ba_label, 0.0)
    # Signal breadth alignment bonus: when 4+ directional signals agree, add confidence boost
    _pos_labels = {"improving", "strongly_improving", "outperforming", "high_quality",
                   "safe", "strong_growth", "moderate_growth", "strong", "positive",
                   "strong_positive", "buying", "bullish", "bullish_flow", "positive_news",
                   "strong_buy", "buy", "accelerating", "mild_acceleration"}
    _neg_labels = {"deteriorating", "lagging", "low_quality", "tight", "negative",
                   "declining", "negative_coverage", "weak", "strong_negative", "selling", "bearish",
                   "bearish_flow", "negative_news", "underperforming", "sell", "strong_sell",
                   "decelerating", "mild_deceleration"}
    all_labels = [cg_label, eq_label, fe_label, accrual_label, ic_label, mom_label, wc_label,
                  ud_label, ins_label, si_label, of_label, ns_label, sm_label, ssc_label, ba_label]
    pos_count = sum(1 for lbl in all_labels if lbl in _pos_labels)
    neg_count = sum(1 for lbl in all_labels if lbl in _neg_labels)
    if pos_count >= 4:
        score += 6.0   # Broad consensus bullish
    elif neg_count >= 4:
        score -= 6.0   # Broad consensus bearish
    score = _clamp(score, 0.0, 100.0)

    confs = []
    for k in ("revenue_trend", "profitability_fcf", "balance_sheet", "guidance_outlook"):
        c = get_sig(k).get("confidence")
        try:
            if c is not None:
                confs.append(float(c))
        except Exception:
            pass
    avg_conf = sum(confs) / len(confs) if confs else 0.35

    pos = sum(1 for x in (r, p, b, g) if x > 0)
    neg = sum(1 for x in (r, p, b, g) if x < 0)
    consistency = 1.0
    if pos > 0 and neg > 0:
        consistency = 0.5
    if neg >= 3:
        consistency = 0.6
    if pos >= 3:
        consistency = 0.8

    # v2 conviction: wider range, less clustering at 50-60
    if ANALYST_CONVICTION_V2_ENABLED:
        # signal_count bonus: more populated signals → higher conviction
        signal_pop = sum(1 for k in ("revenue_trend", "profitability_fcf", "balance_sheet",
                                      "guidance_outlook", "sell_side_consensus", "insider_activity",
                                      "forensic_risk", "management_sentiment")
                         if get_sig(k).get("label") not in (None, "unknown", ""))
        pop_bonus = min(signal_pop * 2.5, 20.0)  # 0-20 points from signal coverage
        conviction = 10.0 + 55.0 * _clamp(avg_conf, 0.0, 1.0) + 15.0 * consistency + pop_bonus
    else:
        conviction = 20.0 + 40.0 * _clamp(avg_conf, 0.0, 1.0) + 20.0 * consistency
    conviction = _clamp(conviction, 0.0, 100.0)

    if score >= 62:
        view = "POSITIVE"
    elif score >= 50:
        view = "NEUTRAL"
    else:
        view = "NEGATIVE"

    return (score, conviction, view)


# app/engines/analyst.py

def _llm_analyze_symbol(
    *,
    symbol: str,
    name: str | None,
    sector: str | None,
    screener_score: float | None,
    risk_band: str | None,
    evidence: list[dict[str, Any]],
    facts_context: dict[str, Any] | None = None,
    price_context: dict[str, Any] | None = None,
    knowledge_context: str | None = None,
) -> dict[str, Any]:
    """
    LLM analyzes narrative evidence. Facts are provided as *context* (not quotes) to help avoid "unknown"
    when tables are missing from excerpts. LLM MUST still not invent facts; we will also merge deterministically.
    """
    _is_claude_analyst = ANALYST_MODEL.startswith("claude-")
    _has_key = (
        (_is_claude_analyst and bool(getattr(settings, "ANTHROPIC_API_KEY", "")))
        or (not _is_claude_analyst and bool(getattr(settings, "OPENAI_API_KEY", "")))
    )
    if ANALYST_DISABLE_LLM or not _has_key:
        return {"_disabled": True}

    ev_blocks = []
    for e in evidence:
        ev_blocks.append(
            {
                "doc_id": e.get("id"),
                "doc_type": e.get("doc_type"),
                "published_at": _json_safe(e.get("published_at")),  # already safe
                "title": e.get("title"),
                "source_url": e.get("source_url"),
                "excerpt": e.get("content") or "",
            }
        )

    system = (
        "You are a senior buy-side equity analyst at a top-tier investment firm, writing a "
        "decision-ready investment thesis for an individual investor with finance literacy. "
        "Your output must match the depth and specificity of a professional research note: "
        "every claim cites a specific number, every risk names a mechanism and magnitude, "
        "every catalyst has timing. Write with conviction but ground everything in evidence.\n\n"
        "QUALITY STANDARD:\n"
        "- The thesis paragraph must be 4-6 sentences explaining WHAT the company does, WHY "
        "  the thesis works NOW, and WHAT the key value driver is — with specific data points.\n"
        "- Bull/bear cases must each have a short TITLE (3-6 words) and a BODY (2-3 sentences) "
        "  that cites specific numbers from the filings or market data.\n"
        "- why_now must name a specific catalyst with timing and dollar/percentage impact.\n"
        "- Scenario triggers must name exact metrics, threshold values, and price impact.\n"
        "- Monitoring conditions must be specific enough to be machine-checkable.\n\n"
        "SECTOR-AWARE ANALYSIS:\n"
        "- Utilities, REITs, and financials normally operate with high leverage — high ROE "
        "combined with low operating margins is sector-appropriate, NOT an accounting red flag.\n"
        "- The 'ebitda_margin' metric in the data is actually Operating Income / Revenue "
        "(EBIT proxy, not true EBITDA). For capital-intensive sectors (utilities, industrials, "
        "energy), true EBITDA margin is significantly higher due to large D&A.\n"
        "- Before flagging leverage or margin inconsistencies as risks, compare against "
        "sector norms rather than cross-sector averages.\n\n"
        "CRITICAL RULES:\n"
        "1. Ground every signal label in counted evidence: confidence = supporting/total (cap 0.90, floor 0.20).\n"
        "2. Quotes must appear VERBATIM in evidence excerpts — zero tolerance for invented quotes.\n"
        "3. Use label 'unknown' with confidence ≤ 0.40 if evidence is insufficient.\n"
        "4. Do not provide personalized investment advice.\n"
        "Return VALID JSON ONLY (no markdown, no commentary outside JSON)."
    )

    # make facts_context JSON-serializable (datetimes/decimals)
    facts_context_safe = _json_safe(facts_context) if facts_context else None

    user = {
        "task": "Analyze the company with structured chain-of-thought reasoning, then produce signals and investment view.",
        "company": {
            "symbol": symbol,
            "name": name,
            "sector": sector,
            "screener_score_total": screener_score,
            "risk_band": risk_band,
        },
        "facts_context": facts_context_safe,
        "price_context": _json_safe(price_context) if price_context else None,
        "knowledge_base_context": knowledge_context if knowledge_context else None,
        "evidence": ev_blocks,
        "reasoning_steps": [
            "Step 1 — Evidence count: For each signal (revenue_trend, profitability_fcf, balance_sheet, guidance_outlook), count how many evidence lines or facts_context data points support it vs. contradict it.",
            "Step 2 — Signal assignment: Assign the label that matches the majority of counted evidence. Set confidence = supporting_count / total_relevant_count (cap at 0.90, floor at 0.20). If total_relevant_count < 2, set confidence ≤ 0.50 and label 'unknown' if ambiguous.",
            "Step 3 — Bull trigger: Identify the single most impactful positive catalyst with a specific metric target and estimated upside % if that target is hit.",
            "Step 4 — Bear trigger: Identify the single most damaging risk event with a specific metric threshold and estimated downside % if breached.",
        ],
        "output_schema": {
            "reasoning": {
                "revenue_trend": "1-2 sentences: found X supporting / Y contradicting data points. Trend is [label] because [specific evidence].",
                "profitability_fcf": "1-2 sentences: same structure.",
                "balance_sheet": "1-2 sentences: same structure.",
                "guidance_outlook": "1-2 sentences: same structure.",
            },
            "summary": "string (4-6 sentences: paragraph explaining WHAT the company does, WHY the thesis works NOW, and the KEY VALUE DRIVER. Must cite specific data points: revenue growth rates, margins, multiples, market share figures. This is the core thesis — write it like a senior analyst's conviction paragraph.)",
            "why_now": "string (1-2 sentences: the specific catalyst making this actionable TODAY — name the event, its timing, and its dollar/percentage impact on the stock.)",
            "bull_cases": [
                {"title": "string (3-6 word title e.g. 'Services flywheel accelerating')", "body": "string (2-3 sentences citing specific numbers from filings/data: revenue figures, growth rates, margin impacts)"},
                {"title": "string", "body": "string"},
                {"title": "string", "body": "string"},
                {"title": "string", "body": "string"},
            ],
            "bear_cases": [
                {"title": "string (3-6 word title e.g. 'China revenue at risk')", "body": "string (2-3 sentences naming the mechanism, magnitude, and trigger for the risk)"},
                {"title": "string", "body": "string"},
                {"title": "string", "body": "string"},
                {"title": "string", "body": "string"},
            ],
            "signals": {
                "revenue_trend": {"label": "improving|flat|deteriorating|unknown", "confidence": "0.20..0.90", "data_point_count": "int"},
                "profitability_fcf": {"label": "improving|flat|deteriorating|unknown", "confidence": "0.20..0.90", "data_point_count": "int"},
                "balance_sheet": {"label": "strong|ok|risky|unknown", "confidence": "0.20..0.90", "data_point_count": "int"},
                "guidance_outlook": {"label": "positive|mixed|negative|unknown", "confidence": "0.20..0.90", "data_point_count": "int"},
            },
            "red_flags": ["string (must be directly supported by evidence)"],
            "catalysts": ["string (specific milestone with timing if known)"],
            "quotes": [{"doc_id": "int", "quote": "string ≤25 words verbatim from excerpt", "why_it_matters": "string (1-2 sentences: WHY this quote matters for the investment thesis — not just 'supports thesis' but specific implication)"}],
            "scenario_triggers": {
                "bull": "If [SPECIFIC METRIC] reaches [TARGET VALUE], stock likely reaches $[PRICE] ([+X%] upside from current). Catalyst: [what drives it].",
                "base": "Current trajectory with [METRIC] at [LEVEL] implies $[PRICE] ([+/-X%] from current).",
                "bear": "If [SPECIFIC METRIC] falls below [THRESHOLD], stock likely drops to $[PRICE] ([-X%] downside from current). Trigger: [what causes it].",
            },
            "monitoring": {
                "falsifier": "string (the single condition that would invalidate the entire thesis — e.g. 'If gross margin falls below 38% for two consecutive quarters, the premium pricing thesis is broken')",
                "watch_triggers": [
                    "string (specific metric + threshold that would change the view — e.g. 'Services revenue growth decelerating below 10% YoY')",
                    "string",
                    "string",
                    "string",
                ],
            },
        },
        "requirements": [
            "reasoning field is REQUIRED — fill before assigning signal labels.",
            "data_point_count in each signal = integer count of supporting evidence lines/facts.",
            "confidence ≤ 0.50 when data_point_count < 2.",
            "scenario_triggers MUST include specific metric, target value, and price impact for all three scenarios.",
            "Quotes must appear verbatim in excerpts — zero tolerance for invented quotes.",
            "summary MUST be 4-6 sentences with specific data points. A one-line summary is UNACCEPTABLE.",
            "bull_cases MUST have 3-4 entries, each with a title AND body citing specific numbers.",
            "bear_cases MUST have 3-4 entries, each with a title AND body naming mechanism and magnitude.",
            "why_now MUST name a specific catalyst with timing — not generic statements.",
            "quotes MUST have exactly 3 entries with specific why_it_matters insights (not generic).",
            "monitoring.falsifier MUST be a single specific, machine-checkable condition.",
            "monitoring.watch_triggers MUST have 3-4 specific metric+threshold conditions.",
        ],
    }

    if _is_claude_analyst:
        result = _llm_analyze_symbol_claude(system=system, user=user)
        # Fallback to OpenAI if Claude fails (e.g. no credits, rate limit)
        if result.get("_error") and bool(getattr(settings, "OPENAI_API_KEY", "")):
            log.info("Claude LLM failed, falling back to OpenAI: %s", result.get("_error", "")[:80])
            result = _llm_analyze_symbol_openai(system=system, user=user)
        return result
    else:
        return _llm_analyze_symbol_openai(system=system, user=user)


def _llm_analyze_symbol_openai(*, system: str, user: dict) -> dict[str, Any]:
    """OpenAI path — JSON mode response."""
    from openai import OpenAI
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    # If ANALYST_MODEL is a Claude name (called as fallback when no Anthropic key),
    # use the dedicated OpenAI fallback model instead of passing the Claude name to OpenAI.
    _model = (
        getattr(settings, "OPENAI_FALLBACK_MODEL", "gpt-5.2")
        if ANALYST_MODEL.startswith("claude-")
        else ANALYST_MODEL
    )
    try:
        resp = client.chat.completions.create(
            model=_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(user)},
            ],
            max_completion_tokens=3500,
            response_format={"type": "json_object"},
            timeout=ANALYST_TIMEOUT_SECONDS,
        )
        txt = resp.choices[0].message.content or ""
        return _extract_json_from_text(txt) or {}
    except Exception as e:
        log.warning("LLM analyze (openai) failed: %s", e)
        return {"_error": str(e)}


def _llm_analyze_symbol_claude(*, system: str, user: dict) -> dict[str, Any]:
    """Claude path: tool_use for structured output + prompt caching (MCP improvement 2)."""
    import anthropic

    client = anthropic.Anthropic(
        api_key=settings.ANTHROPIC_API_KEY,
        timeout=ANALYST_TIMEOUT_SECONDS * 2,  # Claude tool_use needs more time than OpenAI JSON mode
    )

    analysis_tool = {
        "name": "submit_analysis",
        "description": "Submit the completed stock analysis with institutional-grade depth",
        "input_schema": {
            "type": "object",
            "properties": {
                "reasoning": {
                    "type": "object",
                    "description": "Chain-of-thought: evidence count and signal assignment per dimension",
                    "properties": {
                        "revenue_trend": {"type": "string"},
                        "profitability_fcf": {"type": "string"},
                        "balance_sheet": {"type": "string"},
                        "guidance_outlook": {"type": "string"},
                    },
                },
                "summary": {"type": "string", "description": "4-6 sentence investment thesis paragraph with specific data points"},
                "why_now": {"type": "string", "description": "1-2 sentence catalyst with timing and impact"},
                "bull_cases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "3-6 word title"},
                            "body": {"type": "string", "description": "2-3 sentences citing specific numbers"},
                        },
                        "required": ["title", "body"],
                    },
                    "description": "3-4 bull cases with title and body",
                },
                "bear_cases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "3-6 word title"},
                            "body": {"type": "string", "description": "2-3 sentences naming mechanism and magnitude"},
                        },
                        "required": ["title", "body"],
                    },
                    "description": "3-4 bear cases with title and body",
                },
                "signals": {
                    "type": "object",
                    "description": "Per-signal assessments with label, confidence, data_point_count",
                },
                "red_flags": {"type": "array", "items": {"type": "string"}},
                "catalysts": {"type": "array", "items": {"type": "string"}},
                "quotes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "doc_id": {"type": "integer"},
                            "quote": {"type": "string", "description": "≤25 words verbatim from excerpt"},
                            "why_it_matters": {"type": "string", "description": "Specific insight on investment implication"},
                        },
                    },
                    "description": "3 verbatim quotes from evidence with specific why_it_matters",
                },
                "scenario_triggers": {
                    "type": "object",
                    "properties": {
                        "bull": {"type": "string"},
                        "base": {"type": "string"},
                        "bear": {"type": "string"},
                    },
                    "description": "Specific metric+threshold+price for each scenario",
                },
                "monitoring": {
                    "type": "object",
                    "properties": {
                        "falsifier": {"type": "string", "description": "Single condition that invalidates the thesis"},
                        "watch_triggers": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "3-4 specific metric+threshold conditions to watch",
                        },
                    },
                },
            },
            "required": ["reasoning", "summary", "signals", "bull_cases", "bear_cases", "why_now"],
        },
    }

    try:
        response = client.messages.create(
            model=ANALYST_MODEL,
            max_tokens=3500,
            # Prompt caching: cache the large system prompt across all symbols in a batch run.
            # Cuts cached input token cost ~80% and latency from ~5s to ~1-2s for subsequent calls.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            tools=[analysis_tool],
            tool_choice={"type": "tool", "name": "submit_analysis"},
            messages=[{"role": "user", "content": json.dumps(user)}],
        )
        for block in response.content:
            if block.type == "tool_use":
                return dict(block.input)
        return {"_error": "no tool_use block returned"}
    except Exception as e:
        log.warning("LLM analyze (claude) failed: %s", e)
        return {"_error": str(e)}


def _heuristic_fallback(
    base_screener_score: float,
    evidence_count: int,
) -> tuple[float, float, str, str]:
    evidence_bonus = min(0.25, 0.05 * evidence_count)
    raw = float(base_screener_score) + float(evidence_bonus)

    score = _clamp(50.0 + 20.0 * raw, 0.0, 100.0)
    if score >= 62:
        view = "POSITIVE"
    elif score >= 50:
        view = "NEUTRAL"
    else:
        view = "NEGATIVE"
    conviction = _clamp(25.0 + 10.0 * evidence_count, 0.0, 100.0)
    expl = f"{view}: fallback score from screener_score_total + evidence_bonus (docs={evidence_count})."
    return (score, conviction, view, expl)


@dataclass
class AnalystRow:
    symbol: str
    name: str | None
    sector: str | None
    score: float  # 0..100
    view: str
    conviction: int  # 0..100 int
    explanation_short: str
    checklist: dict[str, Any]
    evidence_ids: list[int]
    sources_used: str


# -------------------------
# -------------------------
# Phase 7.23k/K2 helper — rebuild target_range + upside_pct from LA verdict
# -------------------------
def _la_target_range_from_verdict(
    la_verdict: dict[str, Any],
    current_price: float | None,
) -> tuple[dict[str, Any] | None, float | None]:
    """Extract target_range and upside_pct from a Lead Analyst verdict.

    Phase 7.23k: the batch path's pre-analysis `target_range` (from
    `prepare_symbol_inputs`) can be stale, missing, or clamped to
    current when quant DCF fails or produces a bear-heavy result.
    Once LA has authored per-scenario targets + a probability-weighted
    expected_price, those are authoritative. This helper computes the
    replacement from the verdict.

    Returns (target_range_dict, upside_pct) — either or both may be None
    when the verdict lacks target_base. `current_price` is used to
    compute upside_pct against expected_price (preferred) or
    target_base (fallback).
    """
    tb = la_verdict.get("target_base")
    if tb is None:
        return (None, None)
    tl = la_verdict.get("target_low")
    th = la_verdict.get("target_high")
    exp = la_verdict.get("expected_price")
    probs = la_verdict.get("scenario_probabilities")
    tr = {
        "available": True,
        "target_low": tl,
        "target_base": tb,
        "target_high": th,
        "expected": exp,
        "probabilities": probs,
        "methods": ["lead_analyst_scenarios"],
    }
    headline = exp if exp is not None else tb
    up = None
    if current_price and headline is not None:
        try:
            cp = float(current_price)
            if cp > 0:
                up = float(headline) / cp - 1.0
        except (TypeError, ValueError, ZeroDivisionError):
            pass
    return (tr, up)


# -------------------------
# DB writers (LATEST SCHEMA ONLY)
# -------------------------
def _write_research(
    *,
    run_ts: datetime,
    screener_run_ts: datetime,
    symbol: str,
    name: str | None,
    sector: str | None,
    region: str | None,
    user_id: str | None = None,
    view: str,
    conviction: int,
    score: float | None = None,
    thesis: str,
    risks: str,
    checklist_json: dict[str, Any],
    evidence_ids: list[int],
    price_snapshot: dict[str, Any] | None,
    target_range: dict[str, Any] | None,
    upside_pct: float | None,
    why_now: str | None,
    sources_used: str = SOURCES_USED_DEFAULT,
    model_version: str = "analyst.py:v5",
    insight: str | None = None,
):
    analyst_persistence.write_research(
        run_ts=run_ts,
        screener_run_ts=screener_run_ts,
        symbol=symbol,
        region=region,
        user_id=user_id,
        view=view,
        conviction=conviction,
        score=score,
        thesis=thesis,
        risks=risks,
        checklist_json=checklist_json,
        evidence_ids=evidence_ids,
        price_snapshot=price_snapshot,
        target_range=target_range,
        upside_pct=upside_pct,
        why_now=why_now,
        sources_used=sources_used,
        model_version=model_version,
        insight=insight,
        sanitize_pg_text=_sanitize_pg_text,
        sanitize_obj=_sanitize_obj,
        json_safe=_json_safe,
        safe_float=_safe_float,
    )


def _write_rankings(
    *,
    run_ts: datetime,
    screener_run_ts: datetime,
    region: str | None,
    user_id: str | None = None,
    rows: list[AnalystRow],
    config_snapshot: dict[str, Any],
    price_snapshot_map: dict[str, dict[str, Any] | None] | None = None,
    target_range_map: dict[str, dict[str, Any] | None] | None = None,
    upside_map: dict[str, float | None] | None = None,
    why_now_map: dict[str, str | None] | None = None,
    debate_map: dict[str, dict[str, Any]] | None = None,
):
    analyst_persistence.write_rankings(
        run_ts=run_ts,
        screener_run_ts=screener_run_ts,
        region=region,
        user_id=user_id,
        rows=rows,
        config_snapshot=config_snapshot,
        price_snapshot_map=price_snapshot_map,
        target_range_map=target_range_map,
        upside_map=upside_map,
        why_now_map=why_now_map,
        debate_map=debate_map,
        sources_used_default=SOURCES_USED_DEFAULT,
        sanitize_pg_text=_sanitize_pg_text,
        sanitize_obj=_sanitize_obj,
        json_safe=_json_safe,
        safe_float=_safe_float,
    )


# -------------------------
# Public engine functions (called by routes)
# -------------------------
def _fresh_hybrid_quote(symbol: str) -> dict[str, Any]:
    """Resolve a current quote without borrowing the engine anchor's old spot."""
    try:
        from ..integrations.fmp import get_quote
        quote = get_quote(symbol) or {}
        price = _safe_float(quote.get("price"))
        timestamp = _safe_float(quote.get("timestamp"))
        if not price or price <= 0 or not timestamp:
            return {"ok": False, "reason": "fresh_quote_missing"}
        asof = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - asof).total_seconds() / 3600.0
        if age_hours < 0 or age_hours > HYBRID_QUOTE_STALE_HOURS:
            return {
                "ok": False, "reason": "fresh_quote_stale",
                "age_hours": round(age_hours, 3), "asof_ts": asof.isoformat(),
            }
        return {
            "ok": True,
            "price": price,
            "market_cap": _safe_float(quote.get("marketCap")),
            "currency": quote.get("currency") or "USD",
            "source": "FMP_STABLE_QUOTE",
            "asof_ts": asof.isoformat(),
            "age_hours": round(age_hours, 3),
        }
    except Exception as exc:
        return {"ok": False, "reason": "fresh_quote_error", "detail": str(exc)}


def _enforce_hybrid_result(result: dict[str, Any], symbol: str, *, persist_outputs: bool) -> dict[str, Any]:
    """A single-symbol Hybrid request cannot succeed without one accepted result."""
    out = dict(result or {})
    sym = str(symbol or "").upper()
    symbol_failed = any(
        str(item.get("symbol") or "").upper() == sym
        for item in (out.get("failures") or [])
        if isinstance(item, dict)
    )
    accepted = (
        int(out.get("ready_rankable") or 0) >= 1
        if persist_outputs
        else len(out.get("evaluation_rows") or []) == 1
    )
    if not out.get("ok") or symbol_failed or not accepted:
        out["ok"] = False
        out.setdefault("error", "hybrid_analysis_not_accepted")
    return out


def run_hybrid_analyst(
    symbol: str,
    user_id: str | None = None,
    region: str = "us",
    *,
    persist_outputs: bool = True,
) -> dict[str, Any]:
    """Hybrid depth pass for a symbol surfaced in depth (2026-07-24).

    Reads the thin ``expectations_engine:v1`` row, builds the engine anchor, and
    runs the Lead Analyst narrative loop RE-ROOTED on the engine's valuation —
    persisting a rich ``hybrid:v1`` row (LA-grade cases/scorecard/scenarios with
    the engine's number + calibrated conviction as the headline). Falls back to a
    plain LA run when the symbol has no engine coverage. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": False, "error": "no_symbol"}
    try:
        from sqlalchemy import text
        from ..db import get_engine
        from .hybrid_valuation import anchor_supports_hybrid, engine_anchor_from_row
        from .expectations.read_pref import ENGINE_MV

        anchor = None
        try:
            with get_engine().connect() as conn:
                row = conn.execute(text(
                    "SELECT symbol, region, run_ts, view, conviction, thesis, target_range, "
                    "price_snapshot, upside_pct, checklist_json, thesis_json, model_version "
                    "FROM analyst_research "
                    "WHERE symbol = :s AND model_version = :mv "
                    "ORDER BY run_ts DESC LIMIT 1"
                ), {"s": sym, "mv": ENGINE_MV}).fetchone()
            if row:
                anchor = engine_anchor_from_row(dict(row._mapping))
        except Exception as _re:
            log.warning("run_hybrid_analyst(%s): engine-row read failed: %s", sym, _re)

        if anchor and not anchor_supports_hybrid(anchor):
            log.info(
                "run_hybrid_analyst(%s): anchor lacks a valid absolute-return "
                "distribution; bypassing hybrid before model work",
                sym,
            )
            result = run_analyst_latest(
                symbols_override=[sym], user_id=user_id, region=region,
                persist_outputs=persist_outputs,
            )
            result["hybrid_bypass_reason"] = "missing_valid_absolute_return_distribution"
            result["hybrid_model_invoked"] = False
            return _enforce_hybrid_result(result, sym, persist_outputs=persist_outputs)
        if anchor:
            log.info("run_hybrid_analyst(%s): engine anchor found (p50=%s) — hybrid depth run",
                     sym, anchor.get("p50"))
            quote = _fresh_hybrid_quote(sym)
            if not quote.get("ok"):
                return {
                    "ok": False,
                    "error": "hybrid_fresh_quote_unavailable",
                    "quote_status": quote,
                    "anchor_spot": anchor.get("spot"),
                    "anchor_run_ts": anchor.get("run_ts"),
                }
            result = run_analyst_latest(
                symbols_override=[sym], user_id=user_id, region=region,
                engine_anchor_by_symbol={sym: anchor},
                model_version_override="hybrid:v1",
                persist_outputs=persist_outputs,
                price_override_by_symbol={sym: {
                    "price": quote["price"],
                    "market_cap": quote.get("market_cap"),
                    "currency": quote.get("currency"),
                    "source": quote["source"],
                    "asof_ts": quote["asof_ts"],
                    "anchor_spot": anchor.get("spot"),
                    "anchor_run_ts": anchor.get("run_ts"),
                }},
            )
            return _enforce_hybrid_result(result, sym, persist_outputs=persist_outputs)
        # No engine coverage → uncovered names still get full depth via plain LA.
        log.info("run_hybrid_analyst(%s): no engine row — plain LA depth run", sym)
        result = run_analyst_latest(
            symbols_override=[sym], user_id=user_id, region=region,
            persist_outputs=persist_outputs,
        )
        return _enforce_hybrid_result(result, sym, persist_outputs=persist_outputs)
    except Exception as e:
        log.exception("run_hybrid_analyst(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e)}


def run_analyst_latest(
    top_n: int | None = None,
    process_limit: int | None = None,
    region: str | None = None,
    user_id: str | None = None,
    valuation_methodology: str | None = None,
    symbols_override: list[str] | None = None,
    model_override: str | None = None,
    engine_anchor_by_symbol: dict | None = None,
    model_version_override: str | None = None,
    persist_outputs: bool = True,
    price_override_by_symbol: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """
    Analyst v3 (dual-channel):
    - uses latest screener run_ts
    - narrative evidence from company_docs
    - tabular facts from company_facts -> deterministic trend signals
    - LLM reads narrative (and facts_context), then we MERGE signals (facts fill unknowns)
    - scores independently (0..100)
    - writes analyst_research + analyst_rankings unless persist_outputs=False
    """
    scope_user_id = normalize_user_id(user_id)
    cfg = get_analyst_config_db(user_id=scope_user_id)
    _apply_runtime_config(cfg)

    if persist_outputs:
        _ensure_analyst_region_columns()
        _ensure_analyst_output_columns()

    # screener_run_ts is used for enrichment (pe_fwd, sector, industry, score).
    # It's nice-to-have but not required when the caller already knows which
    # symbols to analyze — click-to-trigger and ad-hoc runs should work even
    # before the screener has produced any results.
    screener_run_ts = _latest_screener_run_ts(region=region, user_id=scope_user_id)
    if not screener_run_ts and not symbols_override:
        return {"ok": False, "error": "No screen_results found and no symbols_override provided."}

    run_ts = _now_utc()
    requested_top_n = int(top_n or DEFAULT_TOP_N)
    top_n = max(1, min(requested_top_n, MAX_ANALYST_SYMBOLS))
    requested_process_limit = int(process_limit) if process_limit else None
    process_limit = (
        max(1, min(requested_process_limit, MAX_ANALYST_SYMBOLS))
        if requested_process_limit is not None
        else MAX_ANALYST_SYMBOLS
    )

    # ── Universe selection ───────────────────────────────────────────────
    # Single source of truth: if the caller passed symbols_override, use it;
    # otherwise delegate to analysis_eligibility.get_analysis_eligible_symbols
    # which returns Pro holdings ∪ top-N screener opportunities.
    held_symbols: set[str] = set()
    _region = region or "us"

    if not symbols_override:
        try:
            from .analysis_eligibility import get_analysis_eligible_symbols
            symbols_override = get_analysis_eligible_symbols(region=_region)
        except Exception as e:
            log.warning("analyst: eligibility lookup failed, aborting: %s", e)
            symbols_override = []

        if not symbols_override:
            return {"ok": False, "error": "No eligible symbols (Pro holdings ∪ screener top-N returned empty)."}

    # Enrich with screener fields (price, sector, industry, score, pe_fwd, ...)
    # when available. Downstream pre-screen logic reads pe_fwd / industry, so
    # we best-effort fetch from the latest screener run. Missing enrichment
    # just means a minimal {symbol, region} row — safe default.
    _enrich_map: dict[str, dict] = {}
    if screener_run_ts:
        try:
            _enriched = _fetch_screen_universe(
                screener_run_ts,
                limit=max(len(symbols_override) + 50, 500),
                region=region, user_id=scope_user_id,
            )
            _enrich_map = {r.get("symbol"): r for r in _enriched if r.get("symbol")}
        except Exception as e:
            log.debug("analyst: screener enrichment unavailable: %s", e)

    universe = []
    for sym in symbols_override:
        base = dict(_enrich_map.get(sym, {}))
        base["symbol"] = sym
        base["region"] = base.get("region") or _region
        universe.append(base)

    # Tag which of these symbols are holdings (for downstream prioritization +
    # skip-overvalued logic that always keeps holdings in the batch).
    try:
        eng = get_engine()
        with eng.connect() as conn:
            _held_rows = conn.execute(text(
                "SELECT DISTINCT symbol FROM portfolio_positions WHERE symbol IS NOT NULL"
            )).fetchall()
            held_symbols = {r[0] for r in _held_rows} & set(symbols_override)
    except Exception:
        held_symbols = set()

    log.info(
        "analyst: universe %d symbols (%d holdings)",
        len(universe), len(held_symbols),
    )

    # Enrich universe with FMP consensus (pe_fwd from DB, no API calls).
    _enrich_universe_multiples(universe)

    sector_medians = _compute_sector_medians(universe)

    # Pre-screen non-holdings: skip symbols that are clearly overvalued
    # (saves expensive LLM calls). Holdings are always analyzed.
    _pre_screened: list[dict[str, Any]] = []
    _skipped_overvalued = 0
    for row in universe:
        sym = row.get("symbol", "")
        if sym in held_symbols:
            _pre_screened.append(row)
            continue
        pe = _safe_float(row.get("pe_fwd"))
        industry = (row.get("industry") or "").strip()
        sector = (row.get("sector") or "Unknown").strip() or "Unknown"
        # Prefer industry-level median for pre-screening
        med_dict = sector_medians.get(industry, {}) if industry else {}
        if not med_dict.get("pe_fwd"):
            med_dict = sector_medians.get(sector, {})
        med = med_dict.get("pe_fwd")
        if pe and med and pe > 2.5 * med:
            _skipped_overvalued += 1
            continue  # clearly overvalued — skip for ideas
        _pre_screened.append(row)
    if _skipped_overvalued:
        log.info("analyst: pre-screen skipped %d obviously overvalued non-holdings", _skipped_overvalued)
    universe = _pre_screened

    config_snapshot = {
        "top_n": top_n,
        "requested_top_n": requested_top_n,
        "process_limit": process_limit,
        "requested_process_limit": requested_process_limit,
        "max_analyst_symbols": MAX_ANALYST_SYMBOLS,
        "region": region,
        "user_id": scope_user_id,
        "min_evidence_docs": MIN_EVIDENCE_DOCS,
        "evidence_max_docs": EVIDENCE_MAX_DOCS,
        "evidence_excerpt_chars": EVIDENCE_EXCERPT_CHARS,
        "facts_enabled": bool(ANALYST_FACTS_ENABLED),
        "facts_max_periods": int(ANALYST_FACTS_MAX_PERIODS),
        "facts_min_points": int(ANALYST_FACTS_MIN_POINTS),
        "facts_target_unit": ANALYST_FACTS_TARGET_UNIT,
        "facts_require_unit": bool(ANALYST_FACTS_REQUIRE_UNIT),
        "facts_concepts": {
            "revenue": REVENUE_CONCEPTS,
            "profit": PROFIT_CONCEPTS,
            "fcf": FCF_CONCEPTS,
        },
        "price_signals": {
            "price_stale_hours": PRICE_STALE_HOURS,
            "target_range_enabled": bool(TARGET_RANGE_ENABLED),
        },
        "composite_weights": {
            "quality": COMPOSITE_W_QUALITY,
            "valuation": COMPOSITE_W_VALUATION,
            "risk": COMPOSITE_W_RISK,
        },
        "valuation_methodology": (
            str(valuation_methodology or "blended").strip().lower()
            if str(valuation_methodology or "").strip().lower() in _ALLOWED_VALUATION_METHODOLOGIES
            else "blended"
        ),
        "llm_model": ANALYST_MODEL,
        "llm_disabled": bool(ANALYST_DISABLE_LLM or not getattr(settings, "OPENAI_API_KEY", None)),
        "scoring": "merged_signals(facts+narrative)->score_0_100; screener score used only as context",
        "eligibility_gate": {
            "min_market_cap": float(ANALYST_ELIGIBILITY_MIN_MARKET_CAP),
            "min_price": float(ANALYST_ELIGIBILITY_MIN_PRICE),
            "min_dollar_vol_90d": float(ANALYST_ELIGIBILITY_MIN_DOLLAR_VOL_90D),
        },
        "readiness_gate": {
            "min_evidence_docs": max(int(ANALYST_READY_MIN_EVIDENCE_DOCS), int(MIN_EVIDENCE_DOCS)),
            "min_revenue_points": int(ANALYST_READY_MIN_REVENUE_POINTS),
            "min_profit_points": int(ANALYST_READY_MIN_PROFIT_POINTS),
            "min_fcf_points": int(ANALYST_READY_MIN_FCF_POINTS),
            "min_fundamentals_points": int(ANALYST_READY_MIN_FUNDAMENTALS_POINTS),
            "min_fact_series_pass": int(ANALYST_READY_MIN_FACT_SERIES_PASS),
            "require_all_fact_series": bool(ANALYST_READY_REQUIRE_ALL_FACT_SERIES),
            "min_history_points": int(ANALYST_READY_MIN_HISTORY_POINTS),
            "allow_quote_only_price": bool(ANALYST_READY_ALLOW_QUOTE_ONLY_PRICE),
            "require_price_sanity_ok": bool(ANALYST_READY_REQUIRE_PRICE_SANITY_OK),
            "require_target_range_available": bool(ANALYST_READY_REQUIRE_TARGET_RANGE),
        },
        "version": "analyst.py:v5",
        "persist_outputs": bool(persist_outputs),
        "price_override_symbols": sorted((price_override_by_symbol or {}).keys()),
    }
    valuation_methodology_norm = config_snapshot["valuation_methodology"]
    readiness_cfg = config_snapshot["readiness_gate"]

    def _make_target_range_fn(fwd_growth: float | None, val_method: str | None):
        """Return a compute_target_range callable closed over fwd_growth and val_method."""
        def _fn(**kwargs: Any) -> dict[str, Any]:
            return _compute_target_range(
                **kwargs,
                valuation_methodology=val_method,
                fwd_growth_pct=fwd_growth,
            )
        return _fn

    ranked_rows: list[AnalystRow] = []
    skipped_no_evidence: list[str] = []
    excluded_non_operating_or_junk: list[dict[str, Any]] = []
    skipped_not_ready: list[dict[str, Any]] = []
    excluded_counts_by_reason: dict[str, int] = {}
    skipped_not_ready_counts: dict[str, int] = {}
    eligible_considered = 0
    failures: list[dict[str, Any]] = []
    price_snapshot_map: dict[str, dict[str, Any] | None] = {}
    target_range_map: dict[str, dict[str, Any] | None] = {}
    upside_map: dict[str, float | None] = {}
    why_now_map: dict[str, str | None] = {}
    debate_map: dict[str, dict[str, Any]] = {}
    evaluation_rows: list[dict[str, Any]] = []

    # Cap processing to process_limit symbols. The universe may be larger (holdings merged
    # for sector median context) but we only analyze up to process_limit symbols.
    _process_cap = process_limit or len(universe)
    _processed_count = 0

    # Pre-compute billing tier once (used inside loop for on-demand depth promotion)
    _is_pro_user = False
    if symbols_override and scope_user_id:
        try:
            from .billing import is_plan_at_least
            _is_pro_user = is_plan_at_least(scope_user_id, "pro")
        except Exception:
            pass

    for i, row in enumerate(universe, start=1):
        if _processed_count >= _process_cap:
            break
        sym = (row.get("symbol") or "").upper().strip()
        if not sym:
            continue
        _price_override = (price_override_by_symbol or {}).get(sym) or {}
        _override_price = _safe_float(_price_override.get("price"))
        if _override_price and _override_price > 0:
            row = dict(row)
            row["price"] = _override_price
            if _safe_float(_price_override.get("market_cap")):
                row["market_cap"] = _safe_float(_price_override.get("market_cap"))
        _processed_count += 1

        # --- ETF routing (Sprint 6) -------------------------------------------
        # Route ETFs to the ETF verdict engine instead of the stock analyst pipeline.
        # Must run BEFORE eligibility check, which rejects ETFs by name pattern.
        if ETF_VERDICT_IN_ANALYST:
            try:
                from .symbol_lifecycle import classify_asset_type
                _asset_type = classify_asset_type(sym)
                if _asset_type in ("equity_etf", "bond_etf", "cash_etf", "alternative"):
                    from .etf_verdict_engine import run_etf_verdict
                    _etf_result = run_etf_verdict(
                        sym, region=region, persist_outputs=persist_outputs,
                    )
                    if _etf_result.get("ok"):
                        eligible_considered += 1
                    else:
                        log.warning("ETF verdict failed for %s: %s", sym, _etf_result.get("error"))
                    continue  # skip stock pipeline either way
            except Exception as e:
                log.warning("ETF routing failed for %s, falling through: %s", sym, e)
        # -----------------------------------------------------------------------

        name = row.get("name")
        sector = row.get("sector")
        risk_band = row.get("risk_band")
        screener_score = _safe_float(row.get("score_total"))
        currency = row.get("currency")

        # Coverage tier lookup — used by downstream phases (3A, 3B, 4A) to gate deep analysis
        if ANALYST_COVERAGE_AWARE and scope_user_id:
            try:
                coverage_tier = get_coverage_tier(scope_user_id, sym)
            except Exception:
                coverage_tier = None
        else:
            coverage_tier = None

        # On-demand research for Pro users: promote to active_coverage for full depth
        if symbols_override and _is_pro_user and coverage_tier != "active_coverage":
            coverage_tier = "active_coverage"

        # System-triggered (batch/scheduler with user_id=None): always full depth
        if symbols_override and not scope_user_id and coverage_tier != "active_coverage":
            coverage_tier = "active_coverage"

        elig = classify_symbol_eligibility(
            row,
            min_market_cap=ANALYST_ELIGIBILITY_MIN_MARKET_CAP,
            min_price=ANALYST_ELIGIBILITY_MIN_PRICE,
            min_dollar_vol_90d=ANALYST_ELIGIBILITY_MIN_DOLLAR_VOL_90D,
        )
        if not bool(elig.get("eligible")):
            reason = str(elig.get("reason") or "ineligible").strip() or "ineligible"
            excluded_counts_by_reason[reason] = int(excluded_counts_by_reason.get(reason) or 0) + 1
            if len(excluded_non_operating_or_junk) < 200:
                excluded_non_operating_or_junk.append({"symbol": sym, "reason": reason})
            continue
        eligible_considered += 1

        # Fetch forward estimates early to pipe consensus growth into DCF
        try:
            _fe_raw_early = market_data.fetch_forward_estimates(sym, region=region)
        except Exception:
            _fe_raw_early = None
        _dcf_fwd_growth: float | None = None
        if _fe_raw_early and int(_fe_raw_early.get("num_analysts") or 0) >= 2:
            _fg = _fe_raw_early.get("fwd_growth_pct")
            if _fg is not None:
                _dcf_fwd_growth = _clamp(float(_fg) / 100.0, TARGET_DCF_MIN_GROWTH, TARGET_DCF_MAX_GROWTH)

        try:
            _quant_baseline = None  # must be defined early — referenced before assignment at L4277

            def _price_bundle_for_this_run(**kwargs: Any) -> dict[str, Any]:
                if not (_override_price and _override_price > 0):
                    return _compute_price_bundle(**kwargs)
                return {
                    "price_snapshot": {
                        "price": _override_price,
                        "currency": _price_override.get("currency") or currency or "USD",
                        "asof_ts": _price_override.get("asof_ts") or run_ts,
                        "source": _price_override.get("source") or "caller_bound_override",
                        "market_cap": (
                            _safe_float(_price_override.get("market_cap"))
                            or _safe_float(row.get("market_cap"))
                        ),
                    },
                    "price_signals": {
                        "available": True,
                        "vol_1y": _safe_float(row.get("vol_1y")),
                        "drawdown_1y": _safe_float(row.get("drawdown_1y")),
                        "mom_12m": _safe_float(row.get("mom_12m")),
                        "price_momentum_12m": _safe_float(row.get("mom_12m")),
                    },
                    "price_sanity": "ok",
                    "price_sanity_detail": "caller_bound_override",
                    "sell_side_consensus": None,
                    "history_points": int(row.get("history_points") or 0),
                    "fetch_errors": [],
                }

            prepared = prepare_symbol_inputs(
                symbol=sym,
                row=row,
                region=region,
                screener_run_ts=screener_run_ts,
                sector=sector,
                sector_medians=sector_medians,
                facts_enabled=ANALYST_FACTS_ENABLED,
                compute_price_bundle=_price_bundle_for_this_run,
                fetch_evidence=_fetch_evidence,
                facts_signals=_facts_signals,
                compute_valuation_signals=_compute_valuation_signals,
                compute_target_range=_make_target_range_fn(
                    _dcf_fwd_growth, valuation_methodology_norm
                ),
                valuation_gap_label=_valuation_gap_label,
                make_checklist_base=_make_checklist_base,
                safe_float=_safe_float,
                safe_pct=_safe_pct,
            )

            if _override_price and _override_price > 0:
                _ps = dict(prepared.get("price_snapshot") or {})
                _ps.update({
                    "price": _override_price,
                    "currency": _price_override.get("currency") or _ps.get("currency") or "USD",
                    "source": _price_override.get("source") or "caller_bound_override",
                    "asof_ts": _price_override.get("asof_ts") or run_ts,
                })
                if _safe_float(_price_override.get("market_cap")):
                    _ps["market_cap"] = _safe_float(_price_override.get("market_cap"))
                prepared["price_snapshot"] = _ps
                prepared["price_for_targets"] = _ps
                prepared["price_sanity"] = "ok"
                prepared["price_sanity_detail"] = "caller_bound_override"

            price_snapshot = prepared["price_snapshot"]
            price_signals = prepared["price_signals"]
            # Enrich price_snapshot with metrics the frontend needs but that are only
            # available after price_signals is computed and screen_row is in scope.
            if price_snapshot is None and isinstance(price_signals, dict) and price_signals.get("available"):
                # Build a minimal snapshot from price history when API was unavailable
                price_snapshot = {"source": "db_history", "currency": currency}
            if price_snapshot is not None and isinstance(price_signals, dict):
                # Only overwrite with price_signals if they have real values
                # (don't clobber FMP-sourced data with None)
                if price_signals.get("high_52w"):
                    price_snapshot["52w_high"] = price_signals["high_52w"]
                if price_signals.get("low_52w"):
                    price_snapshot["52w_low"] = price_signals["low_52w"]
                if price_signals.get("beta"):
                    price_snapshot["beta"] = price_signals["beta"]

                # FMP profile fallback for missing market data (primary paid source)
                if not price_snapshot.get("52w_high") or not price_snapshot.get("beta"):
                    try:
                        from ..integrations.fmp import get_company_profile
                        prof = get_company_profile(symbol)
                        if prof:
                            if not price_snapshot.get("beta"):
                                price_snapshot["beta"] = _safe_float(prof.get("beta"))
                            rng = prof.get("range", "")
                            if rng and "-" in rng:
                                parts = rng.split("-")
                                if not price_snapshot.get("52w_low"):
                                    price_snapshot["52w_low"] = _safe_float(parts[0].strip())
                                if not price_snapshot.get("52w_high"):
                                    price_snapshot["52w_high"] = _safe_float(parts[1].strip())
                            if not price_snapshot.get("div_yield"):
                                price_snapshot["div_yield"] = _safe_float(prof.get("lastDiv"))
                    except Exception:
                        pass

                # Market cap: prefer screener row, fall back to price × shares from company_facts
                mkt_cap = _safe_float(row.get("market_cap"))
                if mkt_cap is None:
                    _px = _safe_float(price_snapshot.get("price"))
                    _shares = None
                    _facts_out_early = prepared.get("facts_out")
                    if isinstance(_facts_out_early, dict):
                        _facts = _facts_out_early.get("facts") or {}
                        _shares = _safe_float(_facts.get("shares_outstanding") or _facts.get("EntityCommonStockSharesOutstanding"))
                    if _px and _shares and _shares > 0:
                        mkt_cap = _px * _shares
                price_snapshot["market_cap"] = mkt_cap
            price_sanity = prepared["price_sanity"]
            price_sanity_detail = prepared["price_sanity_detail"]
            sell_side_consensus = prepared["sell_side_consensus"]
            price_fetch_errors = prepared["price_fetch_errors"]
            valuation = prepared["valuation"]
            price_for_targets = prepared["price_for_targets"]
            evidence = prepared["evidence"]
            evidence_ids = prepared["evidence_ids"]
            facts_out = prepared["facts_out"]
            facts_meta = prepared["facts_meta"]
            target_range = prepared["target_range"]
            upside_pct = prepared["upside_pct"]

            # ── Quant upside fallback when analyst target computation fails ──
            if ANALYST_QUANT_FALLBACK_ENABLED and _quant_baseline:
                _tr_avail = (target_range or {}).get("available") if isinstance(target_range, dict) else False
                if not _tr_avail and _quant_baseline.get("upside_pct") is not None:
                    _q_up = float(_quant_baseline["upside_pct"])
                    _px = _safe_float(prepared.get("price_for_targets")) or _safe_float((prepared.get("price_snapshot") or {}).get("price"))
                    if _px and _px > 0:
                        target_range = {
                            "available": True,
                            "target_base": round(_px * (1.0 + _q_up), 2),
                            "target_low": round(_px * (1.0 + _q_up * 0.6), 2),
                            "target_high": round(_px * (1.0 + _q_up * 1.3), 2),
                            "methods": ["quant_baseline_fallback"],
                            "confidence": min(0.50, float(_quant_baseline.get("confidence") or 0.40)),
                            "flags": ["quant_fallback"],
                        }
                        upside_pct = _q_up
                        log.debug("quant_fallback: %s upside=%.2f%% from universe_scores", sym, _q_up * 100)

            margin_of_safety = prepared["margin_of_safety"]
            valuation_gap_label = prepared["valuation_gap_label"]
            valuation_gap_conf = prepared["valuation_gap_conf"]
            checklist = prepared["checklist"]
            history_points = int(prepared.get("history_points") or 0)
            _ind = (row.get("industry") or "").strip()
            _peer_med = sector_medians.get(_ind, {}) if _ind else {}
            if not _peer_med.get("median_rev_cagr_3y"):
                _peer_med = sector_medians.get(sector or "Unknown", {})
            comp_growth = _compute_competitive_growth(row, _peer_med)
            checklist["competitive_growth"] = comp_growth

            # ── Persist valuation metrics for enrichment layer ────────────
            # These are already computed by _compute_valuation_signals() but
            # were never saved.  symbol_enrichment.py reads them as fallback
            # when screen_results is missing for a symbol.
            _val_metrics: dict[str, Any] = {}
            for _vk in ("pe_fwd", "ps_fwd", "ev_ebitda", "rev_cagr_3y",
                         "fwd_eps_growth", "earnings_yield", "fcf_yield",
                         "vol_1y", "market_cap", "price", "beta"):
                _vv = valuation.get(_vk)
                if _vv is not None:
                    try:
                        _val_metrics[_vk] = round(float(_vv), 6)
                    except (TypeError, ValueError):
                        pass
            # roe / ebitda_margin from screen_row (if screener covered it)
            _roe_raw = _safe_float(row.get("roe"))
            _em_raw = _safe_float(row.get("ebitda_margin"))
            if _roe_raw is not None:
                _val_metrics["roe"] = _roe_raw
            if _em_raw is not None:
                _val_metrics["ebitda_margin"] = _em_raw
                _val_metrics["_margin_note"] = (
                    "ebitda_margin is Operating Income / Revenue (EBIT proxy, not true EBITDA)"
                )
            # Finnhub fallback (already cached from price_bundle step)
            if not _val_metrics.get("roe") or not _val_metrics.get("ebitda_margin"):
                try:
                    from ..integrations.finnhub import get_basic_financials as _get_bf_enrich
                    _bf_enrich = _get_bf_enrich(sym)
                    if _bf_enrich:
                        if not _val_metrics.get("roe"):
                            _roe_fh = _safe_float(_bf_enrich.get("roeTTM"))
                            if _roe_fh is not None:
                                # 2026-05-17 — store in percentage points
                                # (15.0 for 15%) to match screen_results +
                                # frontend `roeRaw > 1` filter.
                                _val_metrics["roe"] = _roe_fh * 100.0 if abs(_roe_fh) < 2.0 else _roe_fh
                        if not _val_metrics.get("ebitda_margin"):
                            _em_fh = _safe_float(_bf_enrich.get("operatingMarginTTM"))
                            if _em_fh is not None:
                                _val_metrics["ebitda_margin"] = _em_fh * 100.0 if abs(_em_fh) < 2.0 else _em_fh
                except Exception:
                    pass
            if _val_metrics:
                checklist["valuation_metrics"] = _val_metrics

            try:
                eq_raw = market_data.fetch_earnings_quality(sym, region=region)
            except Exception:
                eq_raw = None
            eq_signal = _classify_earnings_quality(eq_raw)
            beat_accel_signal = _classify_beat_acceleration(eq_raw)
            checklist["estimate_revision_signal"] = eq_signal
            checklist["beat_acceleration_signal"] = beat_accel_signal
            # Forward EPS growth from consensus estimates (reuse early fetch to avoid duplicate API call)
            fe_raw = _fe_raw_early if _fe_raw_early is not None else market_data.fetch_forward_estimates(sym, region=region)
            fe_signal = _classify_forward_estimates(fe_raw)
            checklist["forward_estimate_signal"] = fe_signal
            # Accrual quality + interest coverage + working capital from company_facts
            facts_sigs = (facts_out.get("signals") or {}) if isinstance(facts_out, dict) else {}
            accrual_signal = facts_sigs.get("earnings_accrual_signal") or {"label": "unknown", "confidence": 0.0}
            ic_signal = facts_sigs.get("interest_coverage_signal") or {"label": "unknown", "confidence": 0.0}
            wc_signal = facts_sigs.get("working_capital_signal") or {"label": "unknown", "confidence": 0.0}
            checklist["earnings_accrual_signal"] = accrual_signal
            checklist["interest_coverage_signal"] = ic_signal
            checklist["working_capital_signal"] = wc_signal
            # Price momentum from price_signals (already computed, includes RSI + MA cross)
            mom_signal = _classify_price_momentum(price_signals if isinstance(price_signals, dict) else None)
            checklist["price_momentum_signal"] = mom_signal
            # Analyst upgrade/downgrade signal (Finnhub hard data)
            try:
                ud_raw = market_data.fetch_upgrade_downgrade_signal(sym, region=region)
            except Exception:
                ud_raw = None
            ud_signal = _classify_upgrade_downgrade(ud_raw)
            checklist["analyst_revision_signal"] = ud_signal
            # Insider sentiment (MSPR via Finnhub)
            try:
                insider_raw = market_data.fetch_insider_sentiment(sym, region=region)
            except Exception:
                insider_raw = None
            insider_signal = {
                "label": (insider_raw or {}).get("label") or "neutral",
                "confidence": (insider_raw or {}).get("confidence") or 0.0,
                "mspr": (insider_raw or {}).get("mspr"),
                "months": (insider_raw or {}).get("months"),
            }
            checklist["insider_sentiment_signal"] = insider_signal
            # Upcoming earnings context (review audit: earnings_engine not wired to analyst)
            if ANALYST_EARNINGS_CONTEXT_ENABLED:
                try:
                    from .earnings_engine import fetch_latest_earnings_event
                    earnings_event = fetch_latest_earnings_event(sym)
                    if earnings_event:
                        checklist["upcoming_earnings"] = {
                            "report_date": earnings_event.get("report_date"),
                            "eps_estimate": earnings_event.get("eps_estimate"),
                            "revenue_estimate": earnings_event.get("revenue_estimate"),
                            "days_until": earnings_event.get("days_until"),
                        }
                except Exception as e:
                    log.debug("earnings context failed for %s: %s", sym, e)
            # Short interest (% of float + trend via Finnhub)
            try:
                si_raw = market_data.fetch_short_interest_signal(sym, region=region)
            except Exception:
                si_raw = None
            si_signal = _classify_short_interest(si_raw)
            checklist["short_interest_signal"] = si_signal
            # Options flow (Polygon: unusual call/put activity signals institutional positioning)
            if ANALYST_OPTIONS_FLOW_ENABLED:
                try:
                    of_raw = market_data.fetch_options_flow_signal(sym, region=region)
                except Exception:
                    of_raw = None
                of_signal = _classify_options_flow(of_raw)
                checklist["options_flow_signal"] = of_signal
            else:
                of_signal = {"label": "neutral", "confidence": 0.0}
            # Graded options-flow sentiment (persisted signal; additive, guarded).
            if ANALYST_OPTIONS_FLOW_SENTIMENT_ENABLED:
                try:
                    from .options_flow_sentiment import fetch_options_flow_sentiment_signal
                    ofs_raw = fetch_options_flow_sentiment_signal(sym, region=region)
                except Exception:
                    ofs_raw = None
                checklist["options_flow_sentiment_score"] = _classify_options_flow_sentiment(ofs_raw)
            # News sentiment (Polygon: aggregate article sentiment last 14 days)
            if ANALYST_NEWS_SENTIMENT_ENABLED:
                try:
                    ns_raw = market_data.fetch_news_sentiment_signal(sym, region=region)
                except Exception:
                    ns_raw = None
                ns_signal = _classify_news_sentiment(ns_raw)
                checklist["news_sentiment_signal"] = ns_signal
            else:
                ns_signal = {"label": "neutral", "confidence": 0.0}
            # Forensic signals (Phase 1B: Beneish M-score, Piotroski F-score, accruals)
            if ANALYST_FORENSIC_ENABLED:
                try:
                    from .forensic_signals import fetch_forensic_signals
                    forensic = fetch_forensic_signals(sym)
                    if forensic:
                        checklist["beneish_flag"] = forensic.get("beneish_flag", False)
                        checklist["piotroski_f"] = forensic.get("piotroski_f")
                        checklist["accruals_ratio"] = forensic.get("accruals_ratio")
                        checklist.setdefault("extra_context", {})
                        checklist["extra_context"]["forensic"] = forensic
                        if forensic.get("beneish_flag"):
                            checklist.setdefault("risk_flags", []).append(
                                "Beneish M-score flags potential earnings manipulation risk"
                            )
                        # Phase 4 forensic depth signals
                        if forensic.get("dso") is not None:
                            checklist["dso"] = forensic["dso"]
                        if forensic.get("dpo") is not None:
                            checklist["dpo"] = forensic["dpo"]
                        if forensic.get("cash_conversion_cycle") is not None:
                            checklist["cash_conversion_cycle"] = forensic["cash_conversion_cycle"]
                        if forensic.get("earnings_sustainability") is not None:
                            checklist["earnings_sustainability"] = forensic["earnings_sustainability"]
                        if forensic.get("rd_intensity_trend") is not None:
                            checklist["rd_intensity_trend"] = forensic["rd_intensity_trend"]
                except Exception as _fe:
                    log.warning("forensic fetch failed for %s: %s", sym, _fe)
            # Insider transactions (Phase 1C: SEC Form 4 net buy/sell signals)
            if ANALYST_INSIDER_ENABLED:
                try:
                    insider_db = _fetch_insider_signals(sym)
                    if insider_db:
                        checklist["insider_net_buy_90d"] = insider_db.get("net_buy_90d_usd")
                        checklist["exec_buy_count"] = insider_db.get("exec_buy_count")
                        checklist.setdefault("extra_context", {})
                        checklist["extra_context"]["insider"] = insider_db
                        if (insider_db.get("exec_buy_count") or 0) >= 2:
                            checklist.setdefault("positive_signals", []).append(
                                f"Executive insider buying: {insider_db['exec_buy_count']} purchases in 90 days"
                            )
                        if (insider_db.get("exec_sell_count") or 0) >= 3:
                            checklist.setdefault("risk_flags", []).append(
                                f"Executive insider selling: {insider_db['exec_sell_count']} sales in 90 days"
                            )
                        # Phase 4 insider depth signals
                        if insider_db.get("cluster_buy_flag"):
                            checklist["cluster_buy_flag"] = True
                            checklist.setdefault("positive_signals", []).append(
                                f"Insider cluster buy: {insider_db.get('cluster_buy_count', 0)} insiders buying within 14d"
                            )
                        if insider_db.get("buy_sell_ratio") is not None:
                            checklist["insider_buy_sell_ratio"] = insider_db["buy_sell_ratio"]
                        if insider_db.get("max_buy_value_usd") is not None:
                            checklist["insider_max_buy_value"] = insider_db["max_buy_value_usd"]
                        if insider_db.get("short_interest_pct") is not None:
                            checklist["short_interest_pct"] = insider_db["short_interest_pct"]
                except Exception as _ie:
                    log.warning("insider fetch failed for %s: %s", sym, _ie)
            # Sector-relative momentum (stock 3m return vs sector ETF 3m return)
            _stock_mom_3m = (price_signals or {}).get("price_momentum_3m") if isinstance(price_signals, dict) else None
            try:
                sm_raw = market_data.fetch_sector_momentum_signal(
                    _stock_mom_3m, sector, region=region
                )
            except Exception:
                sm_raw = None
            sm_signal = _classify_sector_momentum(sm_raw)
            checklist["sector_momentum_signal"] = sm_signal
            # Consensus engine signals (Phase 1A: revision momentum + beat streak)
            if ANALYST_CONSENSUS_ENABLED:
                try:
                    from .consensus_engine import fetch_consensus_signals
                    consensus_signals = fetch_consensus_signals(sym)
                    if consensus_signals:
                        checklist["revision_momentum"] = consensus_signals.get("revision_momentum_90d")
                        checklist["beat_streak"] = consensus_signals.get("beat_streak")
                        checklist["sell_side_pt"] = consensus_signals.get("sell_side_pt_mean")
                        checklist["sell_side_pt_high"] = consensus_signals.get("sell_side_pt_high")
                        checklist["sell_side_pt_low"] = consensus_signals.get("sell_side_pt_low")
                        checklist["sell_side_dispersion"] = consensus_signals.get("sell_side_dispersion")
                        checklist["ntm_eps_est"] = consensus_signals.get("ntm_eps_est")
                        checklist["ntm_rev_est"] = consensus_signals.get("ntm_rev_est")
                        checklist["num_analysts"] = consensus_signals.get("num_analysts")
                        checklist["consensus"] = consensus_signals
                        # Phase 7.25/B5 — surface the consensus provenance
                        # bundle so TargetStrip's tooltip and the sources[]
                        # aggregator can cite the analyst count + vendor
                        # + as-of timestamp. Values are already derived
                        # above; `sell_side_meta` is just a convenient
                        # bundle for downstream readers.
                        checklist["sell_side_meta"] = {
                            "analyst_count": consensus_signals.get("num_analysts"),
                            "fetched_at": consensus_signals.get("fetched_at")
                                or consensus_signals.get("as_of")
                                or consensus_signals.get("ratings_fetched_at"),
                            "provider": consensus_signals.get("source") or "FMP",
                            # Phase 7.27/I3 — bucket distribution so the
                            # TargetStrip tooltip can show "17 analysts:
                            # 12 Buy · 3 Hold · 2 Sell" without a second
                            # DB read client-side.
                            "buy_count": consensus_signals.get("buy_count"),
                            "hold_count": consensus_signals.get("hold_count"),
                            "sell_count": consensus_signals.get("sell_count"),
                        }
                        # Phase 2 consensus depth signals
                        if consensus_signals.get("revision_breadth_90d") is not None:
                            checklist["revision_breadth"] = consensus_signals["revision_breadth_90d"]
                        if consensus_signals.get("estimate_drift_90d") is not None:
                            checklist["estimate_drift"] = consensus_signals["estimate_drift_90d"]
                        if consensus_signals.get("rating_momentum_30d") is not None:
                            checklist["rating_momentum_30d"] = consensus_signals["rating_momentum_30d"]
                        if consensus_signals.get("guidance_vs_consensus_gap") is not None:
                            checklist["guidance_vs_consensus"] = consensus_signals["guidance_vs_consensus_gap"]
                except Exception as e:
                    log.warning("consensus fetch failed for %s: %s", sym, e)

            # FMP upgrades/downgrades consensus
            if ANALYST_CONSENSUS_ENABLED:
                try:
                    from ..integrations import fmp as _fmp
                    ud = _fmp.get_upgrades_downgrades_consensus(sym)
                    if ud:
                        checklist["analyst_buy_pct"] = (
                            round(ud.get("buy", 0) / max(1, ud.get("buy", 0) + ud.get("hold", 0) + ud.get("sell", 0) + ud.get("strongBuy", 0) + ud.get("strongSell", 0)), 3)
                            if any(ud.get(k) for k in ("buy", "hold", "sell", "strongBuy", "strongSell"))
                            else None
                        )
                        checklist["analyst_strong_buy_count"] = ud.get("strongBuy")
                        checklist["analyst_consensus_rating"] = ud.get("consensus")
                except Exception as e:
                    log.debug("upgrades_downgrades fetch failed for %s: %s", sym, e)

            # Filing sentiment (NLP from 8-K/10-K text)
            if ANALYST_FILING_SENTIMENT_ENABLED:
                try:
                    from .filing_sentiment import fetch_filing_sentiment
                    fs = fetch_filing_sentiment(sym)
                    if fs:
                        checklist["management_tone"] = fs.get("management_tone")
                        checklist["guidance_direction"] = fs.get("guidance_direction")
                        checklist["filing_sentiment_score"] = fs.get("sentiment_score")
                        checklist["key_themes"] = fs.get("key_themes")
                        # Phase 2 filing sentiment depth signals
                        if fs.get("guidance_metric"):
                            checklist["guidance_metric"] = fs["guidance_metric"]
                        if fs.get("guidance_range_low") is not None and fs.get("guidance_range_high") is not None:
                            checklist["guidance_range"] = f"{fs['guidance_range_low']}-{fs['guidance_range_high']}"
                        if fs.get("risk_score_delta") is not None:
                            checklist["risk_score_delta"] = fs["risk_score_delta"]
                        if fs.get("new_themes"):
                            checklist["new_risk_themes"] = fs["new_themes"]
                        if fs.get("legal_proceedings_flag"):
                            checklist["legal_proceedings_flag"] = True
                        if fs.get("management_change_flag"):
                            checklist["management_change_flag"] = True
                        if fs.get("material_weakness_flag"):
                            checklist["material_weakness_flag"] = True
                except Exception as e:
                    log.debug("filing_sentiment fetch failed for %s: %s", sym, e)

            # Convert filing_sentiment guidance_direction → guidance_outlook facts signal
            # so _merge_signals has a facts-based fallback when LLM doesn't produce one
            _gd = checklist.get("guidance_direction")
            if _gd and _gd != "not_given" and isinstance(facts_out, dict):
                _gd_map = {"raised": "positive", "lowered": "negative", "maintained": "mixed"}
                _gd_label = _gd_map.get(_gd)
                if _gd_label:
                    facts_out.setdefault("signals", {})["guidance_outlook"] = {
                        "label": _gd_label, "confidence": 0.55,
                    }

            # Factor scores (Phase 2: per-symbol factor loadings)
            if ANALYST_FACTOR_SCORES_ENABLED:
                try:
                    from .factor_exposure import fetch_symbol_factor_scores
                    factor_scores = fetch_symbol_factor_scores(sym)
                    if factor_scores:
                        checklist["factor_beta"] = factor_scores.get("beta")
                        checklist["style_box"] = factor_scores.get("style_box")
                        checklist["factor_scores"] = {
                            k: factor_scores.get(k)
                            for k in ("value", "growth", "momentum", "quality", "risk")
                            if factor_scores.get(k) is not None
                        }
                except Exception as e:
                    log.debug("factor_scores fetch failed for %s: %s", sym, e)

            # Forward model: 3-scenario DCF. Always runs for Lead Analyst —
            # depth is uniform now (coverage_tier gate retired 2026-04-17).
            if ANALYST_USE_FORWARD_MODEL:
                try:
                    from .forward_model import fetch_forward_model
                    forward_model_result = fetch_forward_model(sym)
                    if forward_model_result and forward_model_result.get("data_quality") != "insufficient":
                        iv_json = forward_model_result.get("intrinsic_value_json") or {}
                        base_iv = iv_json.get("base_iv")
                        bull_iv = iv_json.get("bull_iv")
                        bear_iv = iv_json.get("bear_iv")
                        if base_iv:
                            target_range["forward_model"] = {
                                "base": base_iv,
                                "bull": bull_iv,
                                "bear": bear_iv,
                                "method": "forward_model_dcf",
                            }
                            checklist.setdefault("extra_context", {})
                            checklist["extra_context"]["forward_model"] = forward_model_result
                except Exception as e:
                    log.warning("forward model fetch failed for %s: %s", sym, e)

            sources_used_base = "company_docs" + ("+company_facts" if ANALYST_FACTS_ENABLED else "")
            if price_snapshot:
                sources_used_base += "+market_price"
            if sell_side_consensus:
                sources_used_base += "+sell_side_consensus"

            readiness = assess_data_readiness(
                prepared,
                min_evidence_docs=int(readiness_cfg["min_evidence_docs"]),
                min_revenue_points=int(readiness_cfg["min_revenue_points"]),
                min_profit_points=int(readiness_cfg["min_profit_points"]),
                min_fcf_points=int(readiness_cfg["min_fcf_points"]),
                min_fundamentals_points=int(readiness_cfg["min_fundamentals_points"]),
                min_fact_series_pass=int(readiness_cfg["min_fact_series_pass"]),
                require_all_fact_series=bool(readiness_cfg["require_all_fact_series"]),
                min_history_points=int(readiness_cfg["min_history_points"]),
                allow_quote_only_price=bool(readiness_cfg["allow_quote_only_price"]),
                require_price_sanity_ok=bool(readiness_cfg["require_price_sanity_ok"]),
                require_target_range_available=bool(readiness_cfg["require_target_range_available"]),
            )
            if "insufficient_evidence_docs" in (readiness.get("reasons") or []):
                skipped_no_evidence.append(sym)

            checklist["eligibility_gate"] = {"eligible": True, "reason": None}
            checklist["readiness_gate"] = readiness
            checklist["history_points"] = history_points
            checklist["coverage_tier"] = coverage_tier  # Phase 2A: tier-aware routing for future phases

            if not bool(readiness.get("ready")):
                reasons = [str(r).strip() for r in (readiness.get("reasons") or []) if str(r).strip()]
                for reason in reasons:
                    skipped_not_ready_counts[reason] = int(skipped_not_ready_counts.get(reason) or 0) + 1
                if len(skipped_not_ready) < 200:
                    skipped_not_ready.append({"symbol": sym, "reasons": reasons})

                # Pre-launch policy: data-readiness gate failures NO LONGER
                # persist a "Data-readiness gate failed" placeholder row.
                # Persisting those rows had two harmful side effects:
                #   1. They surfaced in the Opportunities widget as
                #      "portfolio_fit" because the channel logic only saw the
                #      legacy POSITIVE/NEUTRAL field, not the gate-failed
                #      thesis ("APO/COF" case 2026-04-17).
                #   2. They masked a missing-data bug as "low conviction
                #      analysis" rather than surfacing the underlying gap.
                # Skip the symbol; the next scheduler pass will retry once
                # upstream data lands.
                reasons_txt = ", ".join(reasons) if reasons else "unknown_gap"
                log.info("analyst: skipping %s — data-readiness gate failed (%s)",
                         sym, reasons_txt)
                continue

            # LLM analysis (narrative) with facts_context (numbers preview)
            facts_context = facts_out.get("facts") if isinstance(facts_out, dict) else None

            # ── Inject quantitative snapshot from checklist into facts_context ──
            # The LLM previously only saw revenue/profit/FCF series + balance_sheet.
            # This adds valuation multiples, forensic scores, sell-side targets,
            # insider activity, and sentiment — all pre-computed by earlier phases.
            if facts_context is not None:
                _quant: dict[str, Any] = {}
                # Valuation
                _vm = checklist.get("valuation_metrics", {})
                for _qk in ("pe_fwd", "ps_fwd", "ev_ebitda", "fcf_yield",
                             "earnings_yield", "roe", "ebitda_margin", "peg_ratio"):
                    _qv = _vm.get(_qk)
                    if _qv is not None:
                        try:
                            _quant[_qk] = round(float(_qv), 3)
                        except (TypeError, ValueError):
                            pass
                _quant["_margin_note"] = "ebitda_margin is Operating Income / Revenue (EBIT proxy, not true EBITDA)"
                # Forensic
                if checklist.get("beneish_flag") is not None:
                    _quant["beneish_m_flag"] = checklist["beneish_flag"]
                _fm = checklist.get("extra_context", {}).get("forensic", {})
                if _fm.get("beneish_m") is not None:
                    try:
                        _quant["beneish_m_score"] = round(float(_fm["beneish_m"]), 2)
                    except (TypeError, ValueError):
                        pass
                if checklist.get("piotroski_f") is not None:
                    _quant["piotroski_f_score"] = checklist["piotroski_f"]
                if checklist.get("accruals_ratio") is not None:
                    try:
                        _quant["accruals_ratio"] = round(float(checklist["accruals_ratio"]), 4)
                    except (TypeError, ValueError):
                        pass
                # Sell-side consensus
                for _qk in ("sell_side_pt", "sell_side_pt_high", "sell_side_pt_low",
                             "num_analysts", "analyst_buy_pct", "revision_momentum",
                             "beat_streak", "ntm_eps_est", "ntm_rev_est"):
                    _qv = checklist.get(_qk)
                    if _qv is not None:
                        try:
                            _quant[_qk] = round(float(_qv), 2) if isinstance(_qv, float) else _qv
                        except (TypeError, ValueError):
                            pass
                # Insider activity
                if checklist.get("insider_net_buy_90d") is not None:
                    _quant["insider_net_buy_90d_usd"] = checklist["insider_net_buy_90d"]
                if checklist.get("exec_buy_count") is not None:
                    _quant["insider_exec_buy_count"] = checklist["exec_buy_count"]
                if checklist.get("insider_buy_sell_ratio") is not None:
                    try:
                        _quant["insider_buy_sell_ratio"] = round(float(checklist["insider_buy_sell_ratio"]), 2)
                    except (TypeError, ValueError):
                        pass
                if checklist.get("cluster_buy_flag"):
                    _quant["insider_cluster_buy"] = True
                # Sentiment
                if checklist.get("management_tone") is not None:
                    try:
                        _quant["management_tone"] = round(float(checklist["management_tone"]), 2)
                    except (TypeError, ValueError):
                        pass
                if checklist.get("filing_sentiment_score") is not None:
                    try:
                        _quant["filing_sentiment_score"] = round(float(checklist["filing_sentiment_score"]), 2)
                    except (TypeError, ValueError):
                        pass
                if checklist.get("guidance_direction"):
                    _quant["guidance_direction"] = checklist["guidance_direction"]
                # Technical
                _pms = checklist.get("price_momentum_signal", {})
                if isinstance(_pms, dict) and _pms.get("rsi_14") is not None:
                    try:
                        _quant["rsi_14"] = round(float(_pms["rsi_14"]), 1)
                    except (TypeError, ValueError):
                        pass
                _ics = checklist.get("interest_coverage_signal", {})
                if isinstance(_ics, dict) and _ics.get("coverage_ratio") is not None:
                    _quant["interest_coverage_ratio"] = _ics["coverage_ratio"]
                # Short interest
                if checklist.get("short_interest_pct") is not None:
                    try:
                        _quant["short_interest_pct"] = round(float(checklist["short_interest_pct"]), 2)
                    except (TypeError, ValueError):
                        pass
                # Upcoming earnings
                _ue = checklist.get("upcoming_earnings", {})
                if isinstance(_ue, dict) and _ue.get("report_date"):
                    _quant["upcoming_earnings"] = {
                        "date": _ue["report_date"],
                        "eps_est": _ue.get("eps_estimate"),
                        "rev_est": _ue.get("revenue_estimate"),
                    }
                if _quant:
                    facts_context["quantitative_snapshot"] = _quant

            merged_signals: dict[str, Any] = {}
            catalysts: list[str] = []

            # Phase 7B: Inject accumulated company knowledge for active_coverage symbols
            _knowledge_context: str | None = None
            if ANALYST_KNOWLEDGE_BASE_ENABLED and coverage_tier == "active_coverage":
                try:
                    from .knowledge_base import get_knowledge, format_for_context
                    _kb_rows = get_knowledge(sym)
                    if _kb_rows:
                        _knowledge_context = format_for_context(_kb_rows)
                        log.debug("knowledge_base: injected %d entries for %s", len(_kb_rows), sym)
                except Exception as _kb_e:
                    log.warning("knowledge_base fetch failed for %s: %s", sym, _kb_e)

            # Load quantitative baseline from universe_scores for blending
            if ANALYST_QUANT_FALLBACK_ENABLED:
                try:
                    _quant_baseline = _load_quant_baseline(sym, region)
                    if _quant_baseline:
                        checklist.setdefault("extra_context", {})
                        checklist["extra_context"]["quant_baseline"] = _quant_baseline
                except Exception as _qb_e:
                    log.warning("quant_baseline load failed for %s: %s", sym, _qb_e)

            # ── Lead Analyst path (quant briefing → agentic Sonnet/Opus loop) ──
            # Phase H5 (2026-05-17): legacy `debate_agent` removed. LA is
            # the sole modern path; if it fails or is disabled the symbol
            # is skipped (legacy single-pass fallback was retired
            # 2026-04-17, see comment below).
            _used_adversarial = False
            if True:
                try:
                    from .quant_briefing import build_quant_briefing
                    from .analyst_modules.evidence import blend_analyst_verdict

                    _qb = build_quant_briefing(
                        symbol=sym, name=name, sector=sector,
                        prepared=prepared, checklist=checklist,
                        target_range=target_range, facts_out=facts_out,
                        sector_medians=_peer_med,
                        quant_baseline=_quant_baseline,
                        coverage_tier=coverage_tier,
                    )
                    _quant_ctx = _qb.to_llm_context()
                    # WS0 — evidence provenance ledger (computed during
                    # to_llm_context); threaded to the LA for persistence.
                    _evidence_ledger = getattr(_qb, "_evidence_ledger", None)
                    _evidence_ctx = "\n\n".join(
                        f"[{doc.get('doc_type', 'filing')}] {str(doc.get('content', ''))[:2000]}"
                        for doc in (evidence or [])[:5]
                    )
                    if _knowledge_context:
                        _evidence_ctx = f"{_knowledge_context}\n\n{_evidence_ctx}"

                    # Lead Analyst Agent path (agentic tool_use loop)
                    from .lead_analyst import (
                        LEAD_ANALYST_ENABLED as _LA_ENABLED,
                        LEAD_ANALYST_MODEL_VERSION as _LA_MODEL_VERSION,
                    )
                    _used_lead_analyst = False
                    _la_cal_ctx = None
                    if _LA_ENABLED:
                        try:
                            from .analyst_calibration import fetch_calibration_context
                            _la_cal_ctx = fetch_calibration_context(sector)
                        except Exception:
                            pass
                        # Phase 5.5c + 5.5e: assemble upcoming catalysts +
                        # management guidance track record. Both degrade
                        # gracefully to None on any DB error.
                        _upcoming = None
                        _track_rec = None
                        try:
                            from .quant_briefing import (
                                get_upcoming_catalysts as _get_up_cat,
                                get_guidance_track_record as _get_track,
                            )
                            from ..db import get_engine as _ge
                            _eng = _ge()
                            with _eng.connect() as _c:
                                _upcoming = _get_up_cat(sym, _c, limit=4)
                                _track_rec = _get_track(sym, _c, lookback_quarters=8)
                        except Exception as _ctx_e:
                            log.debug("LA context (catalysts/guidance) for %s: %s", sym, _ctx_e)

                        try:
                            from .lead_analyst import run_lead_analyst, map_verdict_to_debate_format
                            # Phase 7.23k/K1 — `prepared` has `price_snapshot`
                            # (dict with nested `price`) and `price_for_targets`
                            # (dict with nested `price`), but no top-level
                            # `price` key. The previous `prepared.get("price")`
                            # read always returned None, which cascaded to
                            # `current_price=None` at the reconciler, causing
                            # `_derive_view` to return None → view defaulted to
                            # 'NEUTRAL' regardless of the actual expected_price
                            # magnitude (root cause of NFLX/AMD/MSFT/AVGO/TSLA
                            # view=NEUTRAL on 2026-04-21).
                            _ps = (prepared.get("price_snapshot") or {}) if isinstance(prepared, dict) else {}
                            _pft = (prepared.get("price_for_targets") or {}) if isinstance(prepared, dict) else {}
                            _la_price = _safe_float(_ps.get("price")) or _safe_float(_pft.get("price"))
                            _la_market_cap = _safe_float(_ps.get("market_cap")) if isinstance(_ps, dict) else None
                            _hybrid_anchor = (engine_anchor_by_symbol or {}).get(sym)
                            _la_verdict = run_lead_analyst(
                                symbol=sym,
                                quant_briefing_text=_quant_ctx,
                                evidence_context=_evidence_ctx,
                                sector=sector,
                                price=_la_price,
                                market_cap=_la_market_cap,
                                calibration_context=_la_cal_ctx,
                                upcoming_catalysts=_upcoming,
                                guidance_track_record=_track_rec,
                                conn=None,  # tools manage their own connections
                                model_override=model_override,
                                evidence_ledger=_evidence_ledger,
                                engine_anchor=_hybrid_anchor,
                                price_context={
                                    "price": _la_price,
                                    "currency": _ps.get("currency"),
                                    "asof_ts": _ps.get("asof_ts"),
                                    "source": _ps.get("source"),
                                },
                            )
                            if _la_verdict.get("ok") is not False:
                                # Hybrid: lock the valuation + calibrated headline to the
                                # engine's BEFORE mapping/target-extraction, so the mapped
                                # view/conviction and the extracted target_range are the
                                # engine's. No-op when not a hybrid run.
                                if (
                                    _hybrid_anchor
                                    and _la_verdict.get("_engine_anchor_stage") != "before_narrative"
                                ):
                                    raise RuntimeError(
                                        "hybrid_engine_anchor_not_applied_before_narrative"
                                    )
                                _verdict = map_verdict_to_debate_format(_la_verdict)
                                _used_lead_analyst = True
                                # Phase 7.23k/K2 — replace QUANT pre-analysis
                                # `target_range` / `upside_pct` with LA verdict
                                # values. The quant pipeline ran before LA (and
                                # could produce stale / clamped-to-current /
                                # missing targets for symbols where DCF failed
                                # or produced a bear-heavy result). Now that LA
                                # has authored per-scenario blended prices + a
                                # probability-weighted expected_price, those
                                # are the authoritative numbers.
                                _la_tr, _la_up = _la_target_range_from_verdict(
                                    _la_verdict, _la_price,
                                )
                                if _la_verdict.get("_hybrid_semantic_abstain"):
                                    target_range = None
                                    upside_pct = None
                                elif _la_tr is not None:
                                    target_range = _la_tr
                                if _la_up is not None:
                                    upside_pct = _la_up
                                log.info(
                                    "lead_analyst: completed for %s (view=%s, tb=%s, exp=%s, upside=%s)",
                                    sym, _la_verdict.get("view"),
                                    _la_verdict.get("target_base"),
                                    _la_verdict.get("expected_price"),
                                    upside_pct,
                                )
                            else:
                                log.warning("lead_analyst failed for %s: %s — skipping symbol",
                                            sym, _la_verdict.get("error"))
                        except Exception as _la_e:
                            log.warning("lead_analyst error for %s — skipping symbol: %s", sym, _la_e)

                    # H5 (2026-05-17): legacy `debate_agent` fallback removed.
                    # When LA fails or is disabled, `_used_lead_analyst` stays
                    # False and the `_used_adversarial` skip-check below at
                    # line ~5120 catches the case and skips the symbol.
                    if not _used_lead_analyst:
                        raise RuntimeError("lead_analyst_unavailable")

                    # Build merged_signals base from facts (same as legacy path)
                    _facts_sigs = (facts_out.get("signals") or {}) if isinstance(facts_out, dict) else {}
                    _adv_merged: dict[str, Any] = {}
                    for _fk, _fv in _facts_sigs.items():
                        if isinstance(_fv, dict) and "label" in _fv:
                            _adv_merged[_fk] = _fv

                    analysis = blend_analyst_verdict(
                        verdict=_verdict,
                        quant_briefing=_qb,
                        facts_out=facts_out,
                        checklist=checklist,
                        merged_signals=_adv_merged,
                        score_from_signals=_score_from_signals,
                        heuristic_fallback=_heuristic_fallback,
                        filter_quotes=_filter_quotes,
                        json_safe=_json_safe,
                        symbol=sym,
                    )
                    _used_adversarial = True
                    log.info("lead_analyst: completed for %s (view=%s, conv=%.0f, persist=%s)",
                             sym, analysis.get("view"), analysis.get("score", 0), persist_outputs)
                    # Track freshness for event-driven re-analysis —
                    # but only if debate produced actual content (bull/bear cases).
                    # Empty debate data means adjudicator failed; leave stale so
                    # next run retries instead of skipping for 14 days.
                    _has_debate_content = bool(
                        checklist.get("bull_cases") or checklist.get("bear_cases")
                    )
                    if _has_debate_content and persist_outputs:
                        try:
                            from .symbol_priority import mark_refreshed as _mark_fresh
                            _mark_fresh(sym, "analyst_debate", region or "us")
                        except Exception:
                            pass
                    else:
                        log.warning("adversarial_debate: %s produced empty bull/bear cases — NOT marking fresh", sym)
                except Exception as _adv_e:
                    log.warning("adversarial_debate failed for %s, falling back to legacy: %s", sym, _adv_e)
                    _used_adversarial = False

            # Pre-launch policy: when adversarial/Lead-Analyst path didn't
            # run (LA disabled, eligibility failed, agent crashed), skip
            # the symbol rather than persist a legacy single-pass narrative
            # row. The legacy `_llm_analyze_symbol` + `analyze_narrative_and_facts`
            # path used to write `model_version='analyst.py:v5'` rows that
            # then leaked into the Opportunities widget. Removed 2026-04-17.
            llm_bear_trigger = None
            llm_bull_trigger = None
            llm_base_trigger = None

            if not _used_adversarial:
                log.warning("analyst: skipping %s — Lead Analyst unavailable "
                            "and legacy fallback paths are retired", sym)
                failures.append({"symbol": sym, "error": "lead_analyst_unavailable"})
                continue

            # Phase 7A: log debate metadata if debate ran
            if analysis.get("debate"):
                log.debug("debate metadata stored for %s", sym)
            merged_signals = analysis["merged_signals"]
            catalysts = analysis.get("catalysts") or []
            thesis = analysis.get("thesis", "")
            risks = analysis.get("risks", "")
            sources_used = analysis.get("sources_used", sources_used_base)
            # blend_analyst_verdict returns sources_used as a list; persistence expects a string
            if isinstance(sources_used, list):
                sources_used = "+".join(str(s) for s in sources_used)
            explanation_short = analysis.get("explanation_short", "")

            # Phase 7.22/F6: fail-closed on LLM error theses. When Anthropic
            # or OpenAI APIs fail mid-batch (credit balance, rate-limit, etc),
            # the debate_agent fallback returns a placeholder dict whose
            # `thesis` holds the error message (e.g. "Analysis temporarily
            # unavailable. Please try again shortly." or "Adjudication
            # unavailable: Error code: 400 ..."). These rows were leaking
            # into production with view=POSITIVE and conviction defaults
            # (50-60), surfacing in opportunities with broken cards.
            # Reject persistence — the symbol stays unanalyzed until the
            # next run (when the API is healthy).
            _THESIS_ERROR_PATTERNS = (
                "analysis temporarily unavailable",
                "adjudication unavailable",
                "analysis failed:",
                "bull analysis unavailable",
                "bear analysis unavailable",
            )
            _thesis_lower = (thesis or "").lower()
            if any(p in _thesis_lower for p in _THESIS_ERROR_PATTERNS):
                log.warning(
                    "analyst: skipping %s persist — LLM error thesis detected: %s",
                    sym, (thesis or "")[:120],
                )
                failures.append({"symbol": sym, "error": "llm_error_thesis"})
                continue

            # Inject competitive growth and earnings quality into merged_signals for scoring
            merged_signals["competitive_growth"] = comp_growth
            merged_signals["estimate_revision_signal"] = eq_signal
            merged_signals["forward_estimate_signal"] = fe_signal
            merged_signals["earnings_accrual_signal"] = accrual_signal
            merged_signals["interest_coverage_signal"] = ic_signal
            merged_signals["working_capital_signal"] = wc_signal
            merged_signals["price_momentum_signal"] = mom_signal
            merged_signals["analyst_revision_signal"] = ud_signal
            merged_signals["insider_sentiment_signal"] = insider_signal
            # Phase 1C: SEC Form 4 insider transaction signals
            if ANALYST_INSIDER_ENABLED:
                try:
                    _ins_db = _fetch_insider_signals(sym)
                    if _ins_db:
                        merged_signals["insider_net_buy_90d"] = _ins_db.get("net_buy_90d_usd")
                        merged_signals["exec_buy_count"] = _ins_db.get("exec_buy_count")
                except Exception as _ie2:
                    log.warning("insider merged_signals fetch failed for %s: %s", sym, _ie2)
            merged_signals["short_interest_signal"] = si_signal
            merged_signals["options_flow_signal"] = of_signal
            merged_signals["news_sentiment_signal"] = ns_signal
            merged_signals["sector_momentum_signal"] = sm_signal
            merged_signals["sell_side_consensus_signal"] = _classify_sell_side_consensus(sell_side_consensus)
            merged_signals["beat_acceleration_signal"] = beat_accel_signal

            # Bind quant_baseline into composite score via partial so ranking.py
            # doesn't need to know about it
            import functools
            _composite_fn = _compute_composite_score
            if _quant_baseline:
                _composite_fn = functools.partial(
                    _compute_composite_score, quant_baseline=_quant_baseline
                )

            # When adversarial debate ran, apply quality_adjustment from arbitrator
            _quality_fn = _score_quality_component
            if _used_adversarial and analysis.get("quality_adjustment"):
                _q_adj = float(analysis["quality_adjustment"])
                _orig_quality_fn = _score_quality_component
                def _quality_fn_with_adj(merged_signals_arg: dict) -> float:
                    base = _orig_quality_fn(merged_signals_arg)
                    return _clamp(base + _q_adj, 0.0, 100.0)
                _quality_fn = _quality_fn_with_adj

            # Lead Analyst's view + conviction are authoritative when it ran.
            # Thread them through so finalize_symbol_decision preserves the
            # agent's verdict instead of re-deriving view from a subset of
            # deterministic signals (the bug fixed 2026-04-17 that flipped
            # ~60% of verdicts).
            _auth_view = None
            _auth_conv = None
            if _used_adversarial:
                _sources = analysis.get("sources_used") or []
                if isinstance(_sources, list) and "lead_analyst" in _sources:
                    _la_view_raw = analysis.get("view")
                    if _la_view_raw in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
                        _auth_view = _la_view_raw
                    _la_conv_raw = analysis.get("score")
                    if _la_conv_raw is not None:
                        try:
                            _auth_conv = float(_la_conv_raw)
                        except (TypeError, ValueError):
                            _auth_conv = None

            decision = finalize_symbol_decision(
                row=row,
                merged_signals=merged_signals,
                facts_out=facts_out if isinstance(facts_out, dict) else None,
                evidence_count=len(evidence),
                price_sanity=price_sanity,
                target_range=target_range,
                upside_pct=upside_pct,
                risk_band=risk_band,
                price_signals=price_signals if isinstance(price_signals, dict) else None,
                price_fetch_errors=price_fetch_errors if isinstance(price_fetch_errors, list) else None,
                price_snapshot=price_snapshot,
                price_sanity_detail=price_sanity_detail,
                sell_side_consensus=sell_side_consensus,
                valuation=valuation,
                catalysts=catalysts if isinstance(catalysts, list) else [],
                valuation_gap_label=valuation_gap_label,
                valuation_gap_conf=valuation_gap_conf,
                margin_of_safety=margin_of_safety,
                checklist=checklist,
                thesis=thesis,
                risks=risks,
                explanation_short=explanation_short,
                disclosure_text=DISCLOSURE_TEXT,
                compute_penalties=_compute_penalties,
                score_quality_component=_quality_fn,
                score_valuation_component=_score_valuation_component,
                score_risk_component=_score_risk_component,
                score_data_quality=_score_data_quality,
                compute_composite_score=_composite_fn,
                clamp=_clamp,
                final_action_from_components=_final_action_from_components,
                apply_valuation_view_guard=_apply_valuation_view_guard,
                build_why_now=_build_why_now,
                consensus_comparison=_consensus_comparison,
                build_rank_reason=_build_rank_reason,
                safe_float=_safe_float,
                safe_pct=_safe_pct,
                json_safe=_json_safe,
                authoritative_view=_auth_view,
                authoritative_conviction=_auth_conv,
            )
            score = float(decision["score"])
            conviction = int(decision["conviction"])
            view = str(decision["view"])
            why_now = decision["why_now"]
            explanation_short = str(decision["explanation_short"])
            checklist = decision["checklist"]

            # Override why_now with LLM's version if substantive (LLM provides specific catalyst)
            llm_why_now = analysis.get("why_now", "").strip()
            if llm_why_now and len(llm_why_now) > 20:
                why_now = llm_why_now

            # Store structured bull/bear cases and monitoring in checklist
            if analysis.get("bull_cases") is not None:
                checklist["bull_cases"] = _json_safe(analysis["bull_cases"])
            if analysis.get("bear_cases") is not None:
                checklist["bear_cases"] = _json_safe(analysis["bear_cases"])
            if analysis.get("monitoring"):
                checklist["monitoring"] = _json_safe(analysis["monitoring"])
            if analysis.get("debate"):
                debate_map[sym] = analysis["debate"]

            # Prepend competitive growth and earnings quality context to why_now
            prefixes: list[str] = []
            if eq_signal.get("label") == "improving":
                br_pct = int(round(float(eq_signal.get("beat_rate") or 0) * 100))
                prefixes.append(f"Consistent earnings beats ({br_pct}% last 4Q);")
            if comp_growth.get("label") == "outperforming" and comp_growth.get("excess_pct") is not None:
                prefixes.append(f"Growing +{comp_growth['excess_pct']:.1f}pp faster than sector peers;")
            if prefixes:
                prefix_str = " ".join(prefixes)
                why_now = f"{prefix_str} {why_now}".strip() if why_now else prefix_str

            # Compute bear/base/bull scenarios and wire in LLM triggers
            scenarios = _compute_scenarios(
                target_range=target_range or {},
                current_price=_safe_float((price_snapshot or {}).get("price")),
                conviction=conviction,
                risk_band=risk_band,
            )
            if scenarios:
                if isinstance(scenarios.get("bear"), dict):
                    scenarios["bear"]["trigger"] = llm_bear_trigger
                if isinstance(scenarios.get("bull"), dict):
                    scenarios["bull"]["trigger"] = llm_bull_trigger
                if isinstance(scenarios.get("base"), dict) and llm_base_trigger:
                    scenarios["base"]["trigger"] = llm_base_trigger
                checklist["scenarios"] = scenarios

            evaluation_rows.append({
                "symbol": sym,
                "model_version": (model_version_override or _LA_MODEL_VERSION),
                "view": view,
                "conviction": conviction,
                "score": score,
                "thesis": thesis,
                "risks": risks,
                "catalysts": catalysts if isinstance(catalysts, list) else [],
                "checklist": _json_safe(checklist),
                "evidence_ids": list(evidence_ids),
                "price_snapshot": _json_safe(price_snapshot),
                "target_range": _json_safe(target_range),
                "upside_pct": _safe_pct(upside_pct),
                "why_now": why_now,
                "sources_used": sources_used,
                "engine_anchor": _json_safe((engine_anchor_by_symbol or {}).get(sym)),
            })

            if persist_outputs:
                _write_research(
                    run_ts=run_ts,
                    screener_run_ts=screener_run_ts,
                    symbol=sym,
                    name=name,
                    sector=sector,
                    region=region,
                    user_id=scope_user_id,
                    view=view,
                    conviction=conviction,
                    score=score,
                    thesis=thesis,
                    risks=risks,
                    checklist_json=checklist,
                    evidence_ids=evidence_ids,
                    price_snapshot=price_snapshot,
                    target_range=target_range,
                    upside_pct=_safe_pct(upside_pct),
                    why_now=why_now,
                    sources_used=sources_used,
                    model_version=(model_version_override or _LA_MODEL_VERSION),
                    insight=explanation_short,
                )

            # Phase 3B: Thesis Manager — create or update for active_coverage stocks
            if persist_outputs and ANALYST_THESIS_ENABLED and scope_user_id and coverage_tier == "active_coverage":
                try:
                    from .thesis_manager import get_current_thesis, create_thesis, update_thesis
                    fwd_output = (checklist.get("extra_context") or {}).get("forward_model")
                    analyst_out = {
                        "view": view,
                        "conviction": conviction,
                        "upside_pct": _safe_pct(upside_pct),
                        "why_now": why_now,
                        "key_risks": risks,
                        "target_range": target_range,
                        "checklist": checklist,
                    }
                    thesis_eng = get_engine()
                    with thesis_eng.connect() as thesis_conn:
                        existing = get_current_thesis(sym, scope_user_id, thesis_conn)
                        if existing is None:
                            create_thesis(sym, scope_user_id, analyst_out, fwd_output, thesis_conn)
                            log.info("thesis: created for %s", sym)
                        else:
                            upd = update_thesis(
                                sym, scope_user_id, analyst_out,
                                trigger_event="analyst_run", conn=thesis_conn,
                            )
                            log.info("thesis: updated for %s, type=%s", sym, upd.get("update_type"))
                except Exception as e:
                    log.warning("thesis update failed for %s: %s", sym, e)

            # Phase 5A: Catalyst extraction for active_coverage symbols
            if persist_outputs and ANALYST_CATALYST_ENABLED and coverage_tier == "active_coverage" and scope_user_id:
                try:
                    from .catalyst_engine import run_catalyst_extraction as _run_catalyst_extraction
                    _cat_result = _run_catalyst_extraction(
                        [sym], user_id=scope_user_id, region=region
                    )
                    if _cat_result.get("catalysts_extracted", 0) > 0:
                        log.info(
                            "catalyst: extracted %d for %s",
                            _cat_result["catalysts_extracted"],
                            sym,
                        )
                except Exception as e:
                    log.warning("catalyst extraction failed for %s: %s", sym, e)

            # Phase 7B: Knowledge Base — update from analyst run for active_coverage
            if persist_outputs and ANALYST_KNOWLEDGE_BASE_ENABLED and coverage_tier == "active_coverage":
                try:
                    from .knowledge_base import update_from_analyst
                    _analyst_kb_out = {
                        "view": view,
                        "conviction": conviction,
                        "net_thesis": thesis,
                        "primary_risk": risks,
                    }
                    with get_engine().connect() as _kb_conn:
                        update_from_analyst(symbol=sym, analyst_output=_analyst_kb_out, conn=_kb_conn)
                        _kb_conn.commit()
                except Exception as e:
                    log.warning("knowledge_base update_from_analyst failed for %s: %s", sym, e)

            ranked_rows.append(
                AnalystRow(
                    symbol=sym,
                    name=name,
                    sector=sector,
                    score=float(score),
                    view=view,
                    conviction=int(conviction),
                    explanation_short=explanation_short,
                    checklist=checklist,
                    evidence_ids=evidence_ids,
                    sources_used=sources_used,
                )
            )

            price_snapshot_map[sym] = price_snapshot
            target_range_map[sym] = target_range
            upside_map[sym] = _safe_pct(upside_pct)
            why_now_map[sym] = why_now

            if i % 10 == 0:
                log.info("ANALYST progress %s/%s last=%s evidence=%s", i, len(universe), sym, len(evidence))

        except Exception as e:
            failures.append({"symbol": sym, "error": str(e)})

    ranked_rows.sort(key=lambda r: (r.score, r.conviction), reverse=True)
    top_rows = ranked_rows[:top_n]

    if persist_outputs:
        try:
            _write_rankings(
                run_ts=run_ts,
                screener_run_ts=screener_run_ts,
                region=region,
                user_id=scope_user_id,
                rows=top_rows,
                config_snapshot=config_snapshot,
                price_snapshot_map=price_snapshot_map,
                target_range_map=target_range_map,
                upside_map=upside_map,
                why_now_map=why_now_map,
                debate_map=debate_map,
            )
        except Exception as e:
            failures.append({"symbol": "__rankings__", "error": str(e)})

    log.info(
        "ANALYST complete run_ts=%s screener_run_ts=%s eligible=%s ranked=%s excluded=%s not_ready=%s skipped_no_evidence=%s failures=%s",
        run_ts.isoformat(),
        str(screener_run_ts),
        eligible_considered,
        len(top_rows),
        sum(excluded_counts_by_reason.values()),
        sum(skipped_not_ready_counts.values()),
        len(skipped_no_evidence),
        len(failures),
    )

    requested = [str(s).upper() for s in (symbols_override or []) if s]
    single_symbol_failed = bool(
        len(requested) == 1
        and (
            any(str(item.get("symbol") or "").upper() == requested[0] for item in failures)
            or not any(row.symbol == requested[0] for row in ranked_rows)
        )
    )
    return {
        "ok": not single_symbol_failed,
        "run_ts": run_ts.isoformat(),
        "screener_run_ts": str(screener_run_ts),
        "ranked": len(top_rows),
        "top_n": top_n,
        "user_id": scope_user_id,
        "process_limit": process_limit,
        "eligible_considered": int(eligible_considered),
        "ready_rankable": int(len(ranked_rows)),
        "excluded_non_operating_or_junk": excluded_non_operating_or_junk,
        "excluded_counts_by_reason": excluded_counts_by_reason,
        "skipped_not_ready": skipped_not_ready,
        "skipped_not_ready_counts": skipped_not_ready_counts,
        "skipped_no_evidence": skipped_no_evidence,
        "failures": failures,
        "persistence_mode": "write" if persist_outputs else "evaluation_only",
        "evaluation_rows": evaluation_rows if not persist_outputs else [],
    }


def get_latest_rankings(
    limit: int = 50,
    region: str | None = None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    scope_user_id = normalize_user_id(user_id)
    effective_user_id = scope_user_id
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
        params: dict[str, Any] = {}
        where: list[str] = []
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = scope_user_id
        if where:
            sql += " WHERE " + " AND ".join(where)
        latest = conn.execute(text(sql), params).mappings().first()
        if (not latest or not latest.get("run_ts")) and has_user and scope_user_id != "default":
            params["user_id"] = "default"
            effective_user_id = "default"
            latest = conn.execute(text(sql), params).mappings().first()
        if not latest or not latest.get("run_ts"):
            return []
        rt = latest["run_ts"]

        rows = conn.execute(
            text(
                """
                SELECT
                  r.run_ts,
                  r.screener_run_ts,
                  r.symbol,
                  r.rank,
                  r.analyst_view AS view,
                  r.conviction,
                  r.analyst_score AS score,
                  r.explanation_short,
                  r.evidence_ids,
                  r.sources_used,
                  r.config_snapshot,
                  r.checklist_json,
                  r.price_snapshot,
                  r.target_range,
                  r.upside_pct,
                  r.why_now,
                  r.created_at
                FROM analyst_rankings r
                WHERE r.run_ts = :rt
                  {region_clause}
                  {user_clause}
                ORDER BY r.rank ASC
                LIMIT :lim
                """
                .format(
                    region_clause="AND r.region = :region" if (region and has_region) else "",
                    user_clause="AND r.user_id = :user_id" if has_user else "",
                )
            ),
            {"rt": rt, "lim": int(limit), "user_id": effective_user_id, "region": region},
        ).mappings().all()

    return [_json_safe(dict(r)) for r in rows]


def get_latest_meta(region: str | None = None, user_id: str | None = None) -> dict[str, Any] | None:
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    scope_user_id = normalize_user_id(user_id)
    effective_user_id = scope_user_id
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
        params: dict[str, Any] = {}
        where: list[str] = []
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = scope_user_id
        if where:
            sql += " WHERE " + " AND ".join(where)
        r = conn.execute(text(sql), params).mappings().first()
        if (not r or not r.get("run_ts")) and has_user and scope_user_id != "default":
            params["user_id"] = "default"
            effective_user_id = "default"
            r = conn.execute(text(sql), params).mappings().first()
        if not r or not r.get("run_ts"):
            return None
        run_ts = r["run_ts"]

        meta = conn.execute(
            text(
                """
                SELECT
                  (SELECT MAX(screener_run_ts) FROM analyst_rankings WHERE run_ts = :rt {region_clause} {user_clause}) AS screener_run_ts,
                  (SELECT COUNT(*) FROM analyst_rankings WHERE run_ts = :rt {region_clause} {user_clause}) AS rows_written
                """
                .format(
                    region_clause="AND region = :region" if (region and has_region) else "",
                    user_clause="AND user_id = :user_id" if has_user else "",
                )
            ),
            {"rt": run_ts, "user_id": effective_user_id, "region": region},
        ).mappings().first()

        top = conn.execute(
            text(
                """
                SELECT symbol, screener_run_ts, rank, analyst_score, analyst_view, conviction
                FROM analyst_rankings
                WHERE run_ts = :rt
                  {region_clause}
                  {user_clause}
                ORDER BY rank ASC
                LIMIT 1
                """
                .format(
                    region_clause="AND region = :region" if (region and has_region) else "",
                    user_clause="AND user_id = :user_id" if has_user else "",
                )
            ),
            {"rt": run_ts, "user_id": effective_user_id, "region": region},
        ).mappings().first()

    out: dict[str, Any] = {
        "run_ts": run_ts,
        "screener_run_ts": (meta or {}).get("screener_run_ts"),
        "rows_written": int((meta or {}).get("rows_written") or 0),
    }
    if top:
        out.update(
            {
                "top_symbol": top.get("symbol"),
                "top_rank": top.get("rank"),
                "top_score": _safe_float(top.get("analyst_score")),
                "top_view": top.get("analyst_view"),
                "top_conviction": int(top.get("conviction") or 0),
            }
        )
    return _json_safe(out)


def _refresh_price_snapshot_live(row: dict[str, Any], region: str = "us") -> dict[str, Any]:
    """Overlay the latest `market_price_daily.close` on top of the
    analysis-time `price_snapshot.price` and recompute the row's
    `upside_pct` against the live close. Mutates `row` in place; the
    analysis-time anchors are preserved as `analysis_price`,
    `analysis_ts`, and `upside_pct_at_analysis` so the UI can surface
    drift context (the `MarketStateRow` "Analyzed at $X (Nh ago)"
    microcopy reads `price_snapshot.analysis_price` + `.analysis_ts`).

    Phase Q6 (2026-05-13). Mirror of the Opportunities-engine pattern
    in `opportunities._refresh_live_prices_and_upside()`. Pre-fix the
    detail page showed a price frozen at LA-run time (audit showed
    drifts up to +33.7%, e.g. AMZN $198.79 stored vs $265.82 live).

    Gracefully returns `row` unchanged when:
      - the feature flag is off
      - `price_snapshot` is missing or not a dict
      - `market_price_daily` has no row for the symbol
      - any unexpected exception is raised (best-effort overlay)
    """
    try:
        from ..core.config import settings as _settings
        if not _settings.LA_LIVE_PRICE_OVERLAY:
            return row
    except Exception:
        return row

    try:
        ps = row.get("price_snapshot")
        if not isinstance(ps, dict):
            return row

        sym_raw = row.get("symbol")
        if not sym_raw:
            return row
        sym = str(sym_raw).strip().upper()
        if not sym:
            return row

        _region = (region or row.get("region") or "us").lower()

        with get_engine().connect() as conn:
            r = conn.execute(text(
                "SELECT close, ts FROM market_price_daily "
                "WHERE symbol = :s AND region = :r "
                "ORDER BY ts DESC LIMIT 1"
            ), {"s": sym, "r": _region}).fetchone()

        if not r or r[0] is None:
            return row

        try:
            live = float(r[0])
        except (TypeError, ValueError):
            return row
        if live <= 0:
            return row
        live_ts = r[1]

        # Preserve analysis-time anchor ONCE so repeated reads don't
        # destroy it. (If `analysis_price` already exists, the current
        # `price` is itself a refreshed value from a prior request —
        # keep the original anchor.) Field names match what the
        # frontend already reads at `MarketStateRow:60` and
        # `SymbolHero:144`: `price_snapshot.analysis_price` +
        # `price_snapshot.analysis_ts`.
        if "analysis_price" not in ps:
            old_price = ps.get("price")
            if old_price is not None:
                try:
                    ps["analysis_price"] = float(old_price)
                except (TypeError, ValueError):
                    pass
        if "analysis_ts" not in ps:
            # When the analysis ran. Prefer the row's `run_ts` (the LA
            # invocation timestamp); fall back to the snapshot's own
            # `asof_ts` if `run_ts` is missing for some reason.
            run_ts_val = row.get("run_ts")
            if run_ts_val is not None:
                try:
                    ps["analysis_ts"] = (
                        run_ts_val.isoformat() if hasattr(run_ts_val, "isoformat")
                        else str(run_ts_val)
                    )
                except Exception:
                    pass
            elif ps.get("asof_ts"):
                ps["analysis_ts"] = ps.get("asof_ts")

        ps["price"] = live
        ps["live_price"] = live
        if live_ts is not None:
            # Most consumers expect an ISO string; the market_price_daily
            # row may surface as a datetime depending on driver.
            try:
                ps["last_price_ts"] = (
                    live_ts.isoformat() if hasattr(live_ts, "isoformat") else str(live_ts)
                )
            except Exception:
                pass
        ps["_refreshed"] = True

        # Recompute the top-level `upside_pct` against the live close
        # so the hero's upside % stays in sync with the displayed price.
        # Preserve analysis-time value as `upside_pct_at_analysis`.
        tr = row.get("target_range") or {}
        target_base = None
        if isinstance(tr, dict):
            try:
                target_base = (
                    float(tr.get("target_base")) if tr.get("target_base") is not None else None
                )
            except (TypeError, ValueError):
                target_base = None

        if target_base and target_base > 0:
            try:
                analysis_upside = row.get("upside_pct_at_analysis")
                if analysis_upside is None:
                    analysis_upside = row.get("upside_pct")
                    if analysis_upside is not None:
                        row["upside_pct_at_analysis"] = float(analysis_upside)
                row["upside_pct"] = round((target_base - live) / live, 4)
            except Exception:
                pass

        return row

    except Exception as e:
        log.debug("_refresh_price_snapshot_live(%s) failed: %s",
                  row.get("symbol"), e)
        return row


def is_degraded_verdict(checklist: Any) -> bool:
    """True when a row's verdict was manufactured rather than analysed.

    A run that hits the iteration cap or errors still writes a row — NEUTRAL,
    conviction 40, and a triad that is the DCF scaled by 0.85/1.15. Nothing
    about it looks manufactured to a query that orders by `run_ts` and takes
    the newest, and on 2026-08-28 four symbols were served exactly that.

    Module-level so the read path and its tests share ONE predicate. A test
    that re-implements this would be free to drift from it, which is how a
    guard ends up asserting something the code no longer does.
    """
    ck = checklist
    if isinstance(ck, str):
        try:
            ck = json.loads(ck or "{}")
        except Exception:
            return False
    if not isinstance(ck, dict):
        return False
    if ck.get("analysis_degraded") is True:
        return True
    # Rows written before the flag existed carry the same tell.
    return ck.get("methodology_used") in (["timeout_fallback"], ["error_fallback"])


def get_research(
    symbol: str,
    run_ts: str | None = None,
    region: str | None = None,
    user_id: str | None = None,
    engine_only: bool | None = None,
) -> dict[str, Any] | None:
    # Phase 0 of the driver-model plan (2026-09-05): a single-symbol read
    # serves the engine row only (see read_pref.engine_only). Callers may
    # pass engine_only explicitly; None means the switch decides.
    from .expectations import read_pref as _rp_phase0
    _engine_only = _rp_phase0.engine_only() if engine_only is None else bool(engine_only)
    sym = (symbol or "").upper().strip()
    if not sym:
        return None

    def _coerce_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        if isinstance(value, str) and value.strip():
            try:
                obj = json.loads(value)
                if isinstance(obj, list):
                    return obj
            except Exception:
                return []
        return []

    def _load_packet_row(scope_user_id: str) -> dict[str, Any] | None:
        # Fast-path: packet table already contains consumer-serving fields.
        if not _table_has_column("analyst_analysis_packets", "packet_id"):
            return None

        is_sqlite = get_engine().dialect.name == "sqlite"
        with get_engine().connect() as conn:
            if run_ts:
                sql = """
                    SELECT *
                    FROM analyst_analysis_packets
                    WHERE symbol = :sym
                      AND run_ts = {run_ts_expr}
                """.format(
                    run_ts_expr=":rt" if is_sqlite else "CAST(:rt AS timestamptz)"
                )
                params: dict[str, Any] = {"sym": sym, "rt": run_ts}
            else:
                sql = """
                    SELECT *
                    FROM analyst_analysis_packets
                    WHERE symbol = :sym
                """
                params = {"sym": sym}

            if region and _table_has_column("analyst_analysis_packets", "region"):
                sql += " AND region = :region"
                params["region"] = region
            # F12 — pick the freshest packet across (scope_user, 'default').
            # Previously the filter was `user_id = :user_id` and only fell
            # back to 'default' when the scope user had ZERO rows. Result:
            # if a user had ANY personal packet (e.g. a stale May 3
            # canonical_template row), the system-wide 'default' fresh row
            # (May 5 LLM-prose, post-F8) was never surfaced to that user.
            # By widening the filter to BOTH user_ids and letting
            # `ORDER BY run_ts DESC LIMIT 1` win, the freshest packet is
            # always served — regardless of which user_id wrote it.
            # (Both 'default' and per-user packets come from the same LA
            # pipeline; there's no per-user personalization in the LA
            # output that would justify preferring stale-personal over
            # fresh-default.)
            if _table_has_column("analyst_analysis_packets", "user_id"):
                if scope_user_id and scope_user_id != "default":
                    sql += " AND (user_id IN (:user_id, 'default') OR user_id IS NULL)"
                else:
                    sql += " AND (user_id = :user_id OR user_id IS NULL)"
                params["user_id"] = scope_user_id

            # Strict gating (added 2026-04-17): only fresh `lead_analyst:v1`
            # or `etf_verdict_v1` packet rows surface. Skipped when caller
            # asked for an explicit historical run_ts.
            if not run_ts and _table_has_column("analyst_analysis_packets", "model_version"):
                from datetime import datetime, timedelta, timezone
                # Phase Q5 (2026-05-12) — read from settings, not os.getenv
                # directly, so the symbol-detail cutoff stays aligned with
                # the Opportunities surface cutoff. Pre-Q5 default was 7
                # while opportunities.py defaulted to 30, producing the
                # cutoff-mismatch bug.
                from ..core.config import settings
                _lookback = settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
                sql += f" AND ({read_pref.mv_filter(engine_only=_engine_only)} OR model_version IN ('etf_verdict_v1', 'etf_verdict_rule_v1'))"
                sql += " AND run_ts >= :_la_cutoff"
                params["_la_cutoff"] = datetime.now(timezone.utc) - timedelta(days=_lookback)

            if not run_ts:
                sql += f" ORDER BY {read_pref.mv_prefer_order(engine_only=_engine_only)}run_ts DESC LIMIT 1"
            else:
                sql += " LIMIT 1"

            row = conn.execute(text(sql), params).mappings().first()
            if not row:
                return None

        pkt = dict(row)
        checklist = _coerce_json_obj(pkt.get("checklist_json"))
        evidence_ids = _coerce_list(pkt.get("evidence_ids"))
        price_snapshot = _coerce_json_obj(pkt.get("price_snapshot"))
        target_range = _coerce_json_obj(pkt.get("target_range"))

        # Keep output shape compatible with existing consumer response shaping.
        return _json_safe(
            {
                "run_ts": pkt.get("run_ts"),
                "screener_run_ts": pkt.get("screener_run_ts"),
                "symbol": pkt.get("symbol"),
                "region": pkt.get("region"),
                "user_id": pkt.get("user_id"),
                "sources_used": "analysis_packet",
                "thesis": pkt.get("thesis"),
                "risks": pkt.get("risks"),
                "view": pkt.get("view"),
                "conviction": int(pkt.get("conviction") or 0),
                "notes": None,
                "thesis_json": {"checklist": checklist},
                "evidence_ids": evidence_ids,
                "confidence": None,
                "confidence_reason": None,
                "model_version": "analysis_packet_v1",
                "insight": pkt.get("thesis"),
                "checklist_json": checklist,
                "price_snapshot": price_snapshot,
                "target_range": target_range,
                "upside_pct": _safe_float(pkt.get("upside_pct")),
                "why_now": pkt.get("why_now"),
            }
        )

    scope_user_id = normalize_user_id(user_id)
    # Fast-path packet read disabled 2026-04-17: the
    # `analyst_analysis_packets` table has no `model_version` column, so
    # the strict LA-only gate cannot apply there — packets from legacy
    # write paths (data-readiness-failed rows, analyst.py:v5 era) leak
    # through. Routing through the analyst_research fallback (which IS
    # filtered below) trades a JSON re-parse per request for correctness.
    # Re-enable after adding model_version to the packets schema +
    # backfilling from joined analyst_research rows.
    if False:
        try:
            packet_row = _load_packet_row(scope_user_id)
            if packet_row:
                return packet_row
        except Exception:
            # Packet read should never break the existing research path.
            pass

    # Strict gating (added 2026-04-17): only fresh `lead_analyst:v1` rows
    # surface to the symbol detail page. Stale rows + legacy `analyst.py:v5`
    # rows are treated as "missing" so the route handler's
    # ensure_analysis_for_click can enqueue a fresh Lead Analyst run.
    # When the caller passes an explicit run_ts (historical lookup), the
    # gate is bypassed — caller knows what they want.
    # Phase Q5 (2026-05-12) — read from settings to stay aligned with
    # the Opportunities surface cutoff (see config.py:LEAD_ANALYST_
    # OPPORTUNITY_LOOKBACK_DAYS for the cutoff-mismatch postmortem).
    from ..core.config import settings as _settings_lookback
    _LA_LOOKBACK_DAYS = _settings_lookback.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS

    with get_engine().connect() as conn:
        has_user = _table_has_column("analyst_research", "user_id")
        has_model_version = _table_has_column("analyst_research", "model_version")
        is_sqlite = conn.engine.dialect.name == "sqlite"
        from datetime import datetime, timedelta, timezone
        cutoff = datetime.now(timezone.utc) - timedelta(days=_LA_LOOKBACK_DAYS)

        if run_ts:
            has_region = _table_has_column("analyst_research", "region")
            sql = """
                SELECT *
                FROM analyst_research
                WHERE symbol = :sym
                  AND run_ts = CAST(:rt AS timestamptz)
            """
            params: dict[str, Any] = {"sym": sym, "rt": run_ts}
            if region and has_region:
                sql += " AND region = :region"
                params["region"] = region
            if has_user:
                sql += " AND user_id = :user_id"
                params["user_id"] = scope_user_id
            sql += " LIMIT 1"
            row = conn.execute(text(sql), params).mappings().first()
        else:
            has_region = _table_has_column("analyst_research", "region")
            sql = """
                SELECT *
                FROM analyst_research
                WHERE symbol = :sym
            """
            params: dict[str, Any] = {"sym": sym}
            if region and has_region:
                sql += " AND region = :region"
                params["region"] = region
            # F12 — pick the freshest row across (scope_user, 'default').
            # Previously the filter was `user_id = :user_id` and only fell
            # back to 'default' (line below) when the scope user had ZERO
            # rows. Result: a user with ANY personal row (e.g. a stale
            # canonical_template fallback row from a previous LA run that
            # rejected the LLM draft) was permanently stuck on that stale
            # row, never seeing the system-wide 'default' fresh row from
            # the most recent panel batch. By widening to BOTH user_ids
            # and letting `ORDER BY run_ts DESC LIMIT 1` win, the freshest
            # LA-v2 row is always served. (Both 'default' and per-user
            # rows come from the same Lead Analyst pipeline; no per-user
            # personalization in the LA output that would justify
            # preferring stale-personal over fresh-default.)
            if has_user:
                if scope_user_id and scope_user_id != "default":
                    sql += " AND (user_id IN (:user_id, 'default') OR user_id IS NULL)"
                else:
                    sql += " AND (user_id = :user_id OR user_id IS NULL)"
                params["user_id"] = scope_user_id
            # LA-only + recency gate (only when model_version column exists,
            # which it does in prod; defensive check for legacy migrations).
            if has_model_version:
                # Accept lead_analyst:v1 (equities) OR etf_verdict_v1 (ETFs).
                # Both are written by the unified analyst_research path; the
                # strict gate previously rejected ETF rows even when fresh,
                # leaving the UI permanently stuck on "Deep analysis running".
                sql += f" AND ({read_pref.mv_filter(engine_only=_engine_only)} OR model_version IN ('etf_verdict_v1', 'etf_verdict_rule_v1'))"
                sql += " AND run_ts >= :cutoff"
                params["cutoff"] = cutoff
            # Take a small window rather than LIMIT 1 so a manufactured
            # verdict cannot outrank a real one purely by being newer.
            #
            # A run that hits the iteration cap or errors still writes a row:
            # NEUTRAL, conviction 40, and a triad that is the DCF scaled by
            # 0.85/1.15. It is indistinguishable from analysis on the read
            # path, and on 2026-08-28 four symbols were served exactly that.
            # An older real verdict, clearly dated, beats a fresh fabricated
            # one. Filtered in Python because `checklist_json` is JSONB in
            # Postgres and TEXT in SQLite.
            sql += f" ORDER BY {read_pref.mv_prefer_order(engine_only=_engine_only)}run_ts DESC LIMIT 6"
            _rows = conn.execute(text(sql), params).mappings().all()

            row = next(
                (r for r in _rows if not is_degraded_verdict(r.get("checklist_json"))),
                None)
            if row is None and _rows:
                # Every row in the window is degraded — serve the freshest so
                # the page is not blank, and let the flag travel with it.
                row = _rows[0]

        # Legacy fallback for the explicit-run_ts path (which intentionally
        # filters strictly by user_id). When no row is found and we're not
        # already querying 'default', re-try as 'default'. The non-run_ts
        # branch above already searches both user_ids in a single query.
        if not row and has_user and scope_user_id != "default" and run_ts:
            params["user_id"] = "default"
            row = conn.execute(text(sql), params).mappings().first()
        if not row:
            return None

    safe_row = _json_safe(dict(row))

    try:
        checklist = safe_row.get("checklist_json")
        if isinstance(checklist, dict) and not checklist.get("price_distribution"):
            ps = safe_row.get("price_snapshot")
            _lazy_price_distribution(checklist, ps)
    except Exception as _pd_e:
        log.debug("get_research(%s): lazy price_distribution compute failed: %s", sym, _pd_e)

    # Phase Q6 (2026-05-13) — overlay live `market_price_daily.close` on
    # the analysis-time `price_snapshot.price` so the symbol-detail hero
    # and all downstream consumers (MergedDecisionBand upside, R/R,
    # ScenarioDistribution red/green split, KeyMetricsGrid current
    # price) reflect today's market instead of the frozen value from
    # whenever LA last ran. Audit before this fix: AMZN snapshot
    # $198.79 vs live $265.82 (+33.7%). Helper is best-effort + flag-
    # gated; failure leaves the response unchanged.
    safe_row = _refresh_price_snapshot_live(safe_row, region=region or "us")

    return safe_row


def get_latest_changes(
    limit: int = 10,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    scope_user_id = normalize_user_id(user_id)
    effective_user_id = scope_user_id
    with get_engine().connect() as conn:
        sql = """
            SELECT DISTINCT run_ts
            FROM analyst_rankings
        """
        params: dict[str, Any] = {}
        where: list[str] = []
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = scope_user_id
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY run_ts DESC LIMIT 2"
        run_rows = conn.execute(text(sql), params).all()

        if not run_rows and has_user and scope_user_id != "default":
            params["user_id"] = "default"
            effective_user_id = "default"
            run_rows = conn.execute(text(sql), params).all()

        if not run_rows:
            return {"run_ts": None, "previous_run_ts": None, "changes": []}

        latest = run_rows[0][0]
        previous = run_rows[1][0] if len(run_rows) > 1 else None

        latest_rows = conn.execute(
            text(
                """
                SELECT symbol, rank, analyst_view, analyst_score
                FROM analyst_rankings
                WHERE run_ts = :rt
                  {region_clause}
                  {user_clause}
                ORDER BY rank ASC
                """
                .format(
                    region_clause="AND region = :region" if (region and has_region) else "",
                    user_clause="AND user_id = :user_id" if has_user else "",
                )
            ),
            {"rt": latest, "user_id": effective_user_id, "region": region},
        ).mappings().all()

        prev_rows = []
        if previous is not None:
            prev_rows = conn.execute(
                text(
                    """
                    SELECT symbol, rank, analyst_view, analyst_score
                    FROM analyst_rankings
                    WHERE run_ts = :rt
                      {region_clause}
                      {user_clause}
                    ORDER BY rank ASC
                    """
                    .format(
                        region_clause="AND region = :region" if (region and has_region) else "",
                        user_clause="AND user_id = :user_id" if has_user else "",
                    )
                ),
                {"rt": previous, "user_id": effective_user_id, "region": region},
            ).mappings().all()

    now_map = {str(r["symbol"]): dict(r) for r in latest_rows}
    prev_map = {str(r["symbol"]): dict(r) for r in prev_rows}

    changes: list[dict[str, Any]] = []
    for sym, cur in now_map.items():
        old = prev_map.get(sym)
        if not old:
            changes.append({"symbol": sym, "type": "new", "rank": cur.get("rank"), "prev_rank": None})
            continue
        rank = int(cur.get("rank") or 0)
        prev_rank = int(old.get("rank") or 0)
        delta = prev_rank - rank
        view_changed = (cur.get("analyst_view") or "") != (old.get("analyst_view") or "")
        score_delta = (_safe_float(cur.get("analyst_score")) or 0.0) - (_safe_float(old.get("analyst_score")) or 0.0)
        if delta != 0 or view_changed or abs(score_delta) >= 3.0:
            changes.append(
                {
                    "symbol": sym,
                    "type": "moved",
                    "rank": rank,
                    "prev_rank": prev_rank,
                    "rank_delta": delta,
                    "view": cur.get("analyst_view"),
                    "prev_view": old.get("analyst_view"),
                    "score_delta": round(score_delta, 2),
                }
            )

    for sym, old in prev_map.items():
        if sym not in now_map:
            changes.append({"symbol": sym, "type": "dropped", "rank": None, "prev_rank": old.get("rank")})

    changes.sort(key=lambda x: (0 if x.get("type") == "new" else 1, -abs(int(x.get("rank_delta") or 0))))
    return {
        "run_ts": latest,
        "previous_run_ts": previous,
        "changes": changes[: max(1, int(limit))],
    }


def _split_bullets(text: str | None, *, limit: int = 3) -> list[str]:
    if not text:
        return []
    out: list[str] = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith("-"):
            s = s.lstrip("-").strip()
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _summary_from_thesis(thesis: str | None) -> str | None:
    if not thesis:
        return None
    lines = [ln.strip().lstrip("-").strip() for ln in thesis.strip().splitlines() if ln.strip()]
    if not lines:
        return None
    first = lines[0]
    lowered = first.lower()
    if lowered in ("(no thesis produced)", "no thesis produced", "(no risks produced)", "no risks produced"):
        return None
    return first


def _first_text(val: Any, *keys: str) -> str | None:
    """First non-empty human string from a list of strings/dicts (or a string).
    For dicts, tries `keys` in order. Used for deterministic card-field fallbacks
    when an LLM-authored field (why_now / primary_risk / falsifier) is empty."""
    default_keys = keys or ("title", "text", "body", "label", "trigger", "condition")
    if isinstance(val, str):
        return val.strip() or None
    if isinstance(val, list):
        for item in val:
            if isinstance(item, str) and item.strip():
                return item.strip()
            if isinstance(item, dict):
                for k in default_keys:
                    v = item.get(k)
                    if isinstance(v, str) and v.strip():
                        return v.strip()
    return None


def _lazy_price_distribution(checklist: dict, price_snapshot: Any) -> dict | None:
    """Return existing price_distribution or compute on-the-fly (~50ms)."""
    pd = checklist.get("price_distribution")
    if pd:
        return pd
    try:
        from .price_distribution import compute_price_distribution
        cp: float | None = None
        if isinstance(price_snapshot, dict) and price_snapshot.get("price") is not None:
            cp = float(price_snapshot["price"])
        result = compute_price_distribution(checklist, cp)
        if result:
            checklist["price_distribution"] = result
        return result
    except Exception:
        return None


def _build_idea_payload(row: dict[str, Any]) -> dict[str, Any]:
    checklist = row.get("checklist_json") or {}
    if not isinstance(checklist, dict):
        checklist = {}

    signals = checklist.get("signals_merged") or checklist.get("signals_facts") or checklist.get("signals_llm")
    quotes = _filter_quotes(checklist.get("quotes") or [])
    price_snapshot = row.get("price_snapshot") or checklist.get("price_snapshot")
    target_range = row.get("target_range") or checklist.get("target_range")
    why_now = row.get("why_now") or checklist.get("why_now")
    price_signals = checklist.get("price_signals")
    valuation_gap = checklist.get("valuation_gap")
    price_sanity = checklist.get("price_sanity")
    margin_of_safety = checklist.get("margin_of_safety")
    sell_side_consensus = checklist.get("sell_side_consensus")
    consensus_comparison = checklist.get("consensus_comparison")
    monitoring_triggers = checklist.get("monitoring_triggers")
    falsifier = row.get("falsifier") or checklist.get("falsifier")
    uncertainty_flags = checklist.get("uncertainty_flags")
    decision_card = checklist.get("decision_card")
    data_quality = checklist.get("data_quality")

    # Debate-enriched fields (adversarial pipeline).
    # Phase 7.23l — probability_bull was returning a 0.5 fallback from legacy
    # debate rows, which drove a "1 vs 99" render bug on the card (frontend
    # did Math.round(0.5) without × 100). The authoritative per-scenario
    # probabilities are in checklist.scenario_probabilities AND target_range.
    # probabilities. Pass those through directly and drop the legacy
    # `probability_bull` default — card should read scenario_probabilities.
    # When neither LA nor debate data is present, probability_bull is null
    # (frontend suppresses the scenario bar rather than rendering a fake).
    scenario_probs = None
    tr_dict = target_range if isinstance(target_range, dict) else {}
    ck_probs = checklist.get("scenario_probabilities")
    tr_probs = tr_dict.get("probabilities") if isinstance(tr_dict, dict) else None
    for candidate in (ck_probs, tr_probs):
        if isinstance(candidate, dict) and all(
            isinstance(candidate.get(k), (int, float))
            for k in ("bull", "base", "bear")
        ):
            scenario_probs = {
                "bull": float(candidate["bull"]),
                "base": float(candidate["base"]),
                "bear": float(candidate["bear"]),
            }
            break

    # Per-scenario dollar targets. Prefer checklist's explicit map; fall back
    # to target_range's triad (target_low=bear, target_base=base, target_high=bull).
    per_scenario_blended_prices = None
    ck_psbp = checklist.get("per_scenario_blended_prices")
    if isinstance(ck_psbp, dict) and all(
        isinstance(ck_psbp.get(k), (int, float)) for k in ("bull", "base", "bear")
    ):
        per_scenario_blended_prices = {
            "bull": float(ck_psbp["bull"]),
            "base": float(ck_psbp["base"]),
            "bear": float(ck_psbp["bear"]),
        }
    elif isinstance(tr_dict, dict):
        tl = tr_dict.get("target_low")
        tb = tr_dict.get("target_base")
        th = tr_dict.get("target_high")
        if all(isinstance(v, (int, float)) for v in (tl, tb, th)):
            per_scenario_blended_prices = {
                "bull": float(th), "base": float(tb), "bear": float(tl),
            }

    # Back-compat: probability_bull for legacy components. Only surfaces
    # when scenario_probs is populated; drops silent 0.5 default.
    probability_bull = scenario_probs["bull"] if scenario_probs else None

    # Phase 7.23l — surface the full narrative so the card can show
    # primary risk + variant perception + thesis teaser. These were None
    # on previous payloads; narrative composer (Phase 7.23) authors them.
    primary_risk = row.get("primary_risk") or checklist.get("primary_risk")
    variant_perception = checklist.get("variant_perception")

    _kd_raw = row.get("key_disagreements")
    if isinstance(_kd_raw, str):
        import json as _json_mod
        try:
            _kd_raw = _json_mod.loads(_kd_raw)
        except Exception:
            _kd_raw = None
    key_disagreements = _kd_raw if isinstance(_kd_raw, list) else None
    bull_cases = checklist.get("bull_cases")
    bear_cases = checklist.get("bear_cases")
    debate_used = bool(checklist.get("adversarial_debate_used"))

    thesis = row.get("thesis")
    risks = row.get("risks")
    summary = _summary_from_thesis(thesis) or row.get("insight") or row.get("explanation_short")

    # Deterministic fallbacks so the card's three thesis slots (Why Now / Risk /
    # Test) are never blank when the Lead Analyst left an optional field empty.
    # Risk and Test MUST draw from different sources so they never duplicate.
    risk_bullets = _split_bullets(risks, limit=3) if risks else []
    if not why_now:
        why_now = (
            _first_text(checklist.get("catalysts"), "title", "label", "text", "catalyst")
            or row.get("explanation_short")
            or summary
        )
    if not primary_risk:
        primary_risk = (risk_bullets[0] if risk_bullets else None) \
            or _first_text(bear_cases, "title", "body", "text")
    if not primary_risk:
        # Final tier — canonical_template / risk-less rows (composer failed, agent
        # omitted risks/bear_cases, no _tool_derived to recover). The analyst's own
        # bear scenario is a real, always-present downside; surfacing it guarantees
        # the "Watch out for" tile renders instead of vanishing.
        bear_t = None
        if per_scenario_blended_prices and isinstance(per_scenario_blended_prices.get("bear"), (int, float)):
            bear_t = per_scenario_blended_prices["bear"]
        elif isinstance(tr_dict, dict) and isinstance(tr_dict.get("target_low"), (int, float)):
            bear_t = tr_dict["target_low"]
        if isinstance(bear_t, (int, float)) and bear_t > 0:
            primary_risk = f"Bear case: the downside scenario sees ${bear_t:,.0f}."
    if not falsifier:
        falsifier = (
            _first_text(monitoring_triggers, "trigger", "condition", "label", "text", "title")
            or _first_text(bear_cases, "title", "body", "text")
            or (risk_bullets[1] if len(risk_bullets) > 1 else None)
        )
        # Never let "Test" duplicate "Risk".
        if falsifier and falsifier == primary_risk:
            falsifier = risk_bullets[1] if len(risk_bullets) > 1 else None
            if falsifier == primary_risk:
                falsifier = None

    idea = {
        "symbol": row.get("symbol"),
        "name": row.get("name"),
        "sector": row.get("sector"),
        "view": row.get("view"),
        "conviction": row.get("conviction"),
        "summary": summary,
        "why_now": why_now,
        "key_risks": _split_bullets(risks, limit=3),
        "falsifier": falsifier,
        "monitoring_triggers": monitoring_triggers if isinstance(monitoring_triggers, list) else [],
        "uncertainty_flags": uncertainty_flags if isinstance(uncertainty_flags, list) else [],
        "decision_card": decision_card if isinstance(decision_card, dict) else None,
        "data_quality": data_quality if isinstance(data_quality, dict) else None,
        "evidence_ids": row.get("evidence_ids") or [],
        "evidence_quotes": quotes,
        "signals": signals,
        "price_signals": price_signals,
        "price_sanity": price_sanity,
        "valuation_gap": valuation_gap,
        "margin_of_safety": margin_of_safety,
        "sell_side_consensus": sell_side_consensus,
        "consensus_comparison": consensus_comparison,
        "price_snapshot": price_snapshot,
        "target_range": target_range,
        "upside_pct": row.get("upside_pct"),
        "model_version": row.get("model_version"),
        "last_updated": row.get("run_ts") or row.get("created_at"),
        "source_list": [s for s in str(row.get("sources_used") or "").split("+") if s],
        "disclosure": DISCLOSURE_TEXT,
        # Debate-enriched fields
        "probability_bull": probability_bull,
        "primary_risk": primary_risk,
        "key_disagreements": key_disagreements,
        "bull_cases": bull_cases if isinstance(bull_cases, list) else None,
        "bear_cases": bear_cases if isinstance(bear_cases, list) else None,
        "debate_used": debate_used,
        # Phase 7.23l — authoritative per-scenario metadata for the card.
        # Frontend's ScenarioBar reads scenario_probabilities +
        # per_scenario_blended_prices together to show "Bull 30% $120 |
        # Base 50% $100 | Bear 20% $80" instead of a bare probability bar.
        "scenario_probabilities": scenario_probs,
        "per_scenario_blended_prices": per_scenario_blended_prices,
        "price_distribution": _lazy_price_distribution(checklist, price_snapshot),
        "variant_perception": variant_perception,
        "thesis": thesis,
    }
    return _json_safe(idea)


def fetch_latest_research_for_symbols(
    symbols: list[str],
) -> dict[str, dict[str, Any]]:
    """Batch-fetch latest analyst_research rows (with checklist_json) for given symbols.

    Returns {symbol: row_dict} for symbols that have research data.
    Used by advisor context builder to enrich LLM context with debate data.
    """
    if not symbols:
        return {}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            placeholders = ", ".join(f":s{i}" for i in range(len(symbols)))
            params = {f"s{i}": s for i, s in enumerate(symbols)}
            sql = f"""
                SELECT DISTINCT ON (symbol) symbol, checklist_json, analyst_view,
                       conviction, run_ts
                FROM analyst_research
                WHERE symbol IN ({placeholders})
                ORDER BY symbol, run_ts DESC
            """
            rows = conn.execute(text(sql), params).mappings().all()
        result: dict[str, dict[str, Any]] = {}
        for r in rows:
            d = dict(r)
            ck = d.get("checklist_json")
            if isinstance(ck, str):
                import json as _jmod
                try:
                    d["checklist_json"] = _jmod.loads(ck)
                except Exception:
                    d["checklist_json"] = {}
            result[d["symbol"]] = d
        return result
    except Exception as exc:
        log.warning("fetch_latest_research_for_symbols failed: %s", exc)
        return {}


def get_ideas_today(
    limit: int = 10,
    region: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    has_region = _table_has_column("analyst_rankings", "region")
    has_user = _table_has_column("analyst_rankings", "user_id")
    scope_user_id = normalize_user_id(user_id)
    effective_user_id = scope_user_id
    with get_engine().connect() as conn:
        sql = "SELECT MAX(run_ts) AS run_ts FROM analyst_rankings"
        params: dict[str, Any] = {}
        where: list[str] = []
        if region and has_region:
            where.append("region = :region")
            params["region"] = region
        if has_user:
            where.append("user_id = :user_id")
            params["user_id"] = scope_user_id
        if where:
            sql += " WHERE " + " AND ".join(where)
        latest = conn.execute(text(sql), params).mappings().first()
        if (not latest or not latest.get("run_ts")) and has_user and scope_user_id != "default":
            params["user_id"] = "default"
            effective_user_id = "default"
            latest = conn.execute(text(sql), params).mappings().first()
        if not latest or not latest.get("run_ts"):
            return {"ok": False, "error": "No analyst_rankings available."}
        rt = latest["run_ts"]

        has_region_research = _table_has_column("analyst_research", "region")
        has_user_research = _table_has_column("analyst_research", "user_id")
        # Look at last 7 days of rankings (not just latest run_ts) to accumulate POSITIVE ideas.
        # Use latest ranking per symbol via DISTINCT ON.
        # Use subquery to get latest ranking per symbol, then sort by conviction.
        # DISTINCT ON requires ORDER BY symbol first, so we wrap and re-sort.
        inner_sql = """
            SELECT DISTINCT ON (r.symbol) r.*, a.analyst_view AS a_view,
                   a.conviction AS a_conv, a.upside_pct AS a_upside
            FROM analyst_research r
            JOIN analyst_rankings a
              ON a.run_ts = r.run_ts
             AND a.symbol = r.symbol
            WHERE r.run_ts >= :cutoff
        """
        from datetime import timedelta
        params = {"cutoff": rt - timedelta(days=IDEAS_LOOKBACK_DAYS) if rt else rt}
        if region and has_region_research:
            inner_sql += " AND r.region = :region"
            params["region"] = region
        if region and has_region:
            inner_sql += " AND a.region = :region"
            params["region"] = region
        if has_user_research:
            inner_sql += " AND r.user_id = :user_id"
            params["user_id"] = effective_user_id
        if has_user:
            inner_sql += " AND a.user_id = :user_id"
            params["user_id"] = effective_user_id
        # Ideas feed = BUY ideas only (POSITIVE view).
        # SELL/HOLD recommendations belong on the portfolio holdings card, not ideas.
        # Users can't act on SELL for stocks they don't own.
        inner_sql += " AND a.analyst_view = 'POSITIVE'"
        # Strict gating (added 2026-04-17): research row must be a fresh
        # `lead_analyst:v1` entry. Excludes legacy `analyst.py:v5` POSITIVE
        # rows that were leaking into the ideas widget.
        if _table_has_column("analyst_research", "model_version"):
            inner_sql += " AND r.model_version = 'lead_analyst:v1'"
            inner_sql += " AND r.view = 'POSITIVE'"
        inner_sql += " ORDER BY r.symbol, r.run_ts DESC"
        sql = f"SELECT * FROM ({inner_sql}) sub ORDER BY a_conv DESC LIMIT :lim"
        params["lim"] = int(limit)

        rows = conn.execute(text(sql), params).mappings().all()

    ideas = [_build_idea_payload(dict(r)) for r in rows]

    # Personalize ideas by methodology alignment + portfolio fit
    if user_id:
        try:
            from .portfolio_ideas import rerank_ideas_for_user, METHODOLOGY_IDEAS_ENABLED
            if METHODOLOGY_IDEAS_ENABLED:
                ideas = rerank_ideas_for_user(ideas, user_id, region or "us")
        except Exception as e:
            log.warning("rerank_ideas_for_user failed for %s: %s", user_id, e)

    return {
        "ok": True,
        "run_ts": _json_safe(rt),
        "ideas": ideas,
        "disclosure": DISCLOSURE_TEXT,
    }
