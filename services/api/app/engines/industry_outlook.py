"""Industry outlook orchestrator (Phase 2 of the top-down stack).

NOTE: This is a NEW top-down engine, NOT to be confused with the
existing company-level `industry_analyst.py` / `shared_industry_analyst.py`.
Those aggregate company-level signals up to industry. This engine
synthesizes a top-down macro/industry forecast (cycle position,
demand growth, regulatory pressure, catalysts, risks) using free
public sources + Phase 1's `macro_outlook` table + a single Haiku 4.5
call per GICS industry-group.

The output (`industry_outlook` table) is consumed by Phase 3 (the
calibrator's terminal-growth anchor) and Phase 6 (the LA's macro
context block). This module ONLY produces data — read-side wiring is
out of scope here.

Cadence: quarterly. Cron `job_industry_outlook_quarterly` runs on the
25th of Mar/Jun/Sep/Dec at 06:00 UTC, ~5 days after the FOMC SEP cron
so the macro_outlook table has fresh central tendencies.

Disabled by default; activate with `INDUSTRY_OUTLOOK_ENABLED=1`.

Hard cost ceiling: $100/quarter via the `INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD`
circuit breaker (~$2-3/industry × 25 with prompt caching).
"""
from __future__ import annotations

import json
import logging
import math
import os
import time
import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

INDUSTRY_OUTLOOK_ENABLED = os.getenv("INDUSTRY_OUTLOOK_ENABLED", "0").lower() in (
    "1",
    "true",
    "yes",
)
INDUSTRY_OUTLOOK_HAIKU_MODEL = os.getenv(
    "INDUSTRY_OUTLOOK_HAIKU_MODEL", "claude-haiku-4-5-20251001"
)
INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD = float(
    os.getenv("INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD", "100")
)
INDUSTRY_OUTLOOK_MAX_INDUSTRIES = int(
    os.getenv("INDUSTRY_OUTLOOK_MAX_INDUSTRIES", "30")
)
INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED = os.getenv(
    "INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED", "1"
).lower() in ("1", "true", "yes")


# Haiku 4.5 pricing per 1M tokens (USD).
_PRICE_INPUT = 1.00
_PRICE_OUTPUT = 5.00
_PRICE_CACHE_READ = 0.10
_PRICE_CACHE_CREATE = 1.25


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_VALID_CYCLE_POSITIONS = {
    "early_expansion",
    "mid_expansion",
    "late_expansion",
    "recession",
    "recovery",
}
_VALID_REG_PRESSURES = {"low", "medium", "high", "severe"}
_VALID_CATALYST_SIGNS = {"positive", "negative"}
_VALID_RISK_SEVERITIES = {"low", "medium", "high", "severe"}
# Phase 2 forward demand/supply-balance enums
_VALID_SUPPLY_RESPONSE = {"tightening", "balanced", "loosening"}
_VALID_PRICING_POWER = {"strong", "neutral", "weak"}
_VALID_MARGIN_DIRECTION = {"expanding", "stable", "compressing"}
_VALID_DRIVER_CONTRIBUTION = {"strong", "moderate", "weak"}
_VALID_DRIVER_DIRECTION = {"+", "-"}


def _coerce_growth_fraction(raw: Any) -> float | None:
    """Coerce a growth value to a decimal fraction. Tolerates percentage form
    (|v| in (1.5, 200] → v/100, so Haiku's "30" means 30% → 0.30). Returns a
    sanity-clamped float, or None on anything unparseable. Never raises."""
    if raw is None:
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v) or abs(v) > 200.0:
        return None
    if abs(v) > 1.5:
        v = v / 100.0
    return max(-0.95, min(3.0, v))


def _clean_demand_composition(raw: Any) -> dict[str, Any] | None:
    """Normalize the Phase-6 `demand_composition` object — the headline demand
    decomposed into named end-markets. TOLERANT by design: returns None on any
    malformed top-level shape and silently drops bad components (caps at 4),
    so a bad composition never rejects an otherwise-valid industry view. Never
    raises."""
    if not isinstance(raw, dict):
        return None
    comps_raw = raw.get("components")
    if not isinstance(comps_raw, list):
        return None
    comps: list[dict[str, Any]] = []
    for c in comps_raw:
        if not isinstance(c, dict):
            continue
        name = c.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        item: dict[str, Any] = {"name": name.strip()[:80]}
        sp = c.get("share_pct")
        if sp is not None:
            try:
                spf = float(sp)
                if not (math.isnan(spf) or math.isinf(spf)):
                    item["share_pct"] = max(0.0, min(100.0, spf))
            except (TypeError, ValueError):
                pass
        g = _coerce_growth_fraction(c.get("growth"))
        if g is not None:
            item["growth"] = g
        tr = c.get("trend")
        if isinstance(tr, str) and tr.strip():
            item["trend"] = tr.strip()[:40]
        cg = c.get("consensus_gap")
        if isinstance(cg, str) and cg.strip():
            item["consensus_gap"] = cg.strip()[:240]
        comps.append(item)
        if len(comps) >= 4:
            break
    if not comps:
        return None
    out: dict[str, Any] = {"components": comps}
    hg = _coerce_growth_fraction(raw.get("headline_growth"))
    if hg is not None:
        out["headline_growth"] = hg
    sf = raw.get("swing_factor")
    if isinstance(sf, str) and sf.strip():
        out["swing_factor"] = sf.strip()[:280]
    return out


_VALID_BRIDGE_DIRECTION = {"tailwind", "headwind", "neutral"}


def _clean_margin_composition(raw: Any) -> dict[str, Any] | None:
    """Normalize the Phase-7 `margin_composition` object — the margin move
    decomposed into a named price/cost/mix BRIDGE, plus the competitive basis
    for pricing power. TOLERANT (like demand_composition): None on malformed
    top-level shape; drops bad legs; caps at 4. `competitive_basis` is where
    the competitive landscape enters (per-leg). Never raises."""
    if not isinstance(raw, dict):
        return None
    legs_raw = raw.get("bridge")
    if not isinstance(legs_raw, list):
        return None
    legs: list[dict[str, Any]] = []
    for lg in legs_raw:
        if not isinstance(lg, dict):
            continue
        driver = lg.get("driver")
        if not isinstance(driver, str) or not driver.strip():
            continue
        item: dict[str, Any] = {"driver": driver.strip()[:80]}
        # contribution_bps → clamp to a sane band [-2000, 2000]
        bps = lg.get("contribution_bps")
        if bps is not None:
            try:
                bv = float(bps)
                if not (math.isnan(bv) or math.isinf(bv)):
                    item["contribution_bps"] = max(-2000.0, min(2000.0, bv))
            except (TypeError, ValueError):
                pass
        # direction: explicit tailwind/headwind/neutral, else infer from bps sign
        dr = lg.get("direction")
        if isinstance(dr, str) and dr.strip().lower() in _VALID_BRIDGE_DIRECTION:
            item["direction"] = dr.strip().lower()
        elif "contribution_bps" in item:
            b = item["contribution_bps"]
            item["direction"] = "tailwind" if b > 0 else "headwind" if b < 0 else "neutral"
        mech = lg.get("mechanism")
        if isinstance(mech, str) and mech.strip():
            item["mechanism"] = mech.strip()[:240]
        cb = lg.get("competitive_basis")
        if isinstance(cb, str) and cb.strip():
            item["competitive_basis"] = cb.strip()[:240]
        legs.append(item)
        if len(legs) >= 4:
            break
    if not legs:
        return None
    out: dict[str, Any] = {"bridge": legs}
    ppb = raw.get("pricing_power_basis")
    if isinstance(ppb, str) and ppb.strip():
        out["pricing_power_basis"] = ppb.strip()[:280]
    vc = raw.get("variant_vs_consensus")
    if isinstance(vc, str) and vc.strip():
        out["variant_vs_consensus"] = vc.strip()[:280]
    return out


def _validate_industry_view_schema(
    view: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate an industry-view dict against Phase 2's strict schema.

    Returns (cleaned, None) on success. Returns (None, "<reason>")
    when any rule fails. Numeric fields coerced to float; ints clamped.
    """
    if not isinstance(view, dict):
        return None, "view_not_dict"

    cleaned: dict[str, Any] = {}

    # cycle_position (required, enum, case-insensitive)
    cp_raw = view.get("cycle_position")
    if not isinstance(cp_raw, str):
        return None, "cycle_position_missing_or_not_string"
    cp = cp_raw.strip().lower()
    if cp not in _VALID_CYCLE_POSITIONS:
        return None, f"cycle_position_invalid:{cp_raw}"
    cleaned["cycle_position"] = cp

    # numeric growth fields with bounded ranges. Tolerate percentage form
    # (e.g. Haiku emits 2.8 meaning 2.8%) by coercing |v| in (1.0, 50.0] to v/100.0.
    for key, lo, hi in (
        ("demand_growth_12m", -0.20, 0.50),
        ("demand_growth_3y", -0.10, 0.30),
        ("supply_growth_3y", -0.10, 0.30),
    ):
        raw = view.get(key)
        if raw is None:
            cleaned[key] = None
            continue
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, f"{key}_not_numeric:{raw!r}"
        if math.isnan(v) or math.isinf(v):
            return None, f"{key}_nan_or_inf"
        if abs(v) > 50.0:
            return None, f"{key}_out_of_range:{v} not in [{lo},{hi}]"
        if abs(v) > 1.0:
            original = v
            v = v / 100.0
            log.info(
                "industry_outlook: coerced %s %.2f%% → %.4f decimal",
                key, original, v,
            )
        if v < lo or v > hi:
            return None, f"{key}_out_of_range:{v} not in [{lo},{hi}]"
        cleaned[key] = v

    # regulatory_pressure: supplementary context (NOT the cycle anchor) — an
    # absent/invalid value defaults to neutral "medium" rather than discarding a
    # complete demand+margin view. Same tolerance as confidence_score: the longer
    # Phase-6/7 output makes Haiku drop this trailing enum on ~20% of runs, and a
    # full demand/margin/variant analysis is not worth tossing over it. Only
    # cycle_position stays hard-required (it defines the view).
    rp_raw = view.get("regulatory_pressure")
    rp = rp_raw.strip().lower() if isinstance(rp_raw, str) else ""
    cleaned["regulatory_pressure"] = rp if rp in _VALID_REG_PRESSURES else "medium"

    # catalysts (best-effort list 0..5). An ABSENT/empty list is tolerated and
    # defaults to [] — a model that drops this supplementary list on a long
    # output must NOT cause the whole (otherwise-complete) industry view to be
    # discarded. When PRESENT, each item is still validated strictly.
    cats_raw = view.get("catalysts")
    if cats_raw is None:
        cats_raw = []
    if not isinstance(cats_raw, list):
        return None, "catalysts_not_list"
    if len(cats_raw) > 5:
        return None, f"catalysts_size_out_of_range:{len(cats_raw)}"
    cleaned_cats: list[dict[str, Any]] = []
    for i, c in enumerate(cats_raw):
        if not isinstance(c, dict):
            return None, f"catalyst_{i}_not_dict"
        name = c.get("name")
        if not isinstance(name, str) or not name.strip():
            return None, f"catalyst_{i}_name_invalid"
        try:
            hm = int(c.get("horizon_months"))
        except (TypeError, ValueError):
            return None, f"catalyst_{i}_horizon_months_not_int"
        if hm < 0 or hm > 36:
            return None, f"catalyst_{i}_horizon_months_out_of_range:{hm}"
        sign_raw = c.get("sign")
        if not isinstance(sign_raw, str):
            return None, f"catalyst_{i}_sign_invalid"
        sign = sign_raw.strip().lower()
        if sign not in _VALID_CATALYST_SIGNS:
            return None, f"catalyst_{i}_sign_invalid:{sign_raw}"
        cleaned_cats.append({"name": name.strip(), "horizon_months": hm, "sign": sign})
    cleaned["catalysts"] = cleaned_cats

    # risks (best-effort list 0..5). Same tolerance as catalysts: an absent/empty
    # list defaults to [] (don't discard the whole view); present items validated.
    risks_raw = view.get("risks")
    if risks_raw is None:
        risks_raw = []
    if not isinstance(risks_raw, list):
        return None, "risks_not_list"
    if len(risks_raw) > 5:
        return None, f"risks_size_out_of_range:{len(risks_raw)}"
    cleaned_risks: list[dict[str, Any]] = []
    for i, r in enumerate(risks_raw):
        if not isinstance(r, dict):
            return None, f"risk_{i}_not_dict"
        name = r.get("name")
        if not isinstance(name, str) or not name.strip():
            return None, f"risk_{i}_name_invalid"
        sev_raw = r.get("severity")
        if not isinstance(sev_raw, str):
            return None, f"risk_{i}_severity_invalid"
        sev = sev_raw.strip().lower()
        if sev not in _VALID_RISK_SEVERITIES:
            return None, f"risk_{i}_severity_invalid:{sev_raw}"
        cleaned_risks.append({"name": name.strip(), "severity": sev})
    cleaned["risks"] = cleaned_risks

    # confidence_score ([0,1]): a PRESENT value is validated strictly; an ABSENT
    # value defaults to a neutral 0.5 rather than rejecting the whole view — Haiku
    # intermittently drops this trailing scalar on long outputs, and a complete
    # demand/composition/variant view is not worth discarding over it (same
    # tolerance rationale as catalysts/risks). cycle_position + regulatory_pressure
    # remain hard-required (they define the view).
    conf_raw = view.get("confidence_score")
    if conf_raw is None:
        cleaned["confidence_score"] = 0.5
    else:
        try:
            conf = float(conf_raw)
        except (TypeError, ValueError):
            return None, f"confidence_score_not_numeric:{conf_raw!r}"
        if math.isnan(conf) or math.isinf(conf) or conf < 0.0 or conf > 1.0:
            return None, f"confidence_score_out_of_range:{conf}"
        cleaned["confidence_score"] = conf

    # ── Phase 2 forward demand/supply-balance chain (all OPTIONAL — additive,
    #    nullable; validate shape if present, default None if absent). Keeps
    #    the schema gate tolerant so a partial response still persists the
    #    existing fields rather than getting rejected wholesale. ──

    # demand_drivers (optional list, ≤6)
    dd_raw = view.get("demand_drivers")
    if dd_raw is None:
        cleaned["demand_drivers"] = None
    elif not isinstance(dd_raw, list):
        return None, "demand_drivers_not_list"
    else:
        dd_clean: list[dict[str, Any]] = []
        for i, d in enumerate(dd_raw[:6]):
            if not isinstance(d, dict):
                return None, f"demand_driver_{i}_not_dict"
            ind = d.get("indicator")
            if not isinstance(ind, str) or not ind.strip():
                return None, f"demand_driver_{i}_indicator_invalid"
            item: dict[str, Any] = {"indicator": ind.strip(),
                                    "rationale": str(d.get("rationale", "")).strip()}
            dirn = d.get("direction")
            if isinstance(dirn, str) and dirn.strip() in _VALID_DRIVER_DIRECTION:
                item["direction"] = dirn.strip()
            contrib = d.get("contribution")
            if isinstance(contrib, str) and contrib.strip().lower() in _VALID_DRIVER_CONTRIBUTION:
                item["contribution"] = contrib.strip().lower()
            cv = d.get("current_value")
            if cv is not None:
                try:
                    item["current_value"] = float(cv)
                except (TypeError, ValueError):
                    pass
            dd_clean.append(item)
        cleaned["demand_drivers"] = dd_clean

    # supply_response / pricing_power / margin_direction (optional enums)
    for key, valid in (
        ("supply_response", _VALID_SUPPLY_RESPONSE),
        ("pricing_power", _VALID_PRICING_POWER),
        ("margin_direction", _VALID_MARGIN_DIRECTION),
    ):
        raw = view.get(key)
        if raw is None:
            cleaned[key] = None
        elif isinstance(raw, str) and raw.strip().lower() in valid:
            cleaned[key] = raw.strip().lower()
        else:
            return None, f"{key}_invalid:{raw!r}"

    # demand_supply_balance (optional, [-1, +1])
    bal_raw = view.get("demand_supply_balance")
    if bal_raw is None:
        cleaned["demand_supply_balance"] = None
    else:
        try:
            bal = float(bal_raw)
        except (TypeError, ValueError):
            return None, f"demand_supply_balance_not_numeric:{bal_raw!r}"
        if math.isnan(bal) or math.isinf(bal) or bal < -1.0 or bal > 1.0:
            return None, f"demand_supply_balance_out_of_range:{bal}"
        cleaned["demand_supply_balance"] = bal

    # variant_vs_consensus (optional object {has_variant, claim, evidence})
    vc_raw = view.get("variant_vs_consensus")
    if vc_raw is None:
        cleaned["variant_vs_consensus"] = None
    elif not isinstance(vc_raw, dict):
        return None, "variant_vs_consensus_not_dict"
    else:
        cleaned["variant_vs_consensus"] = {
            "has_variant": bool(vc_raw.get("has_variant", False)),
            "claim": str(vc_raw.get("claim", "")).strip(),
            "evidence": str(vc_raw.get("evidence", "")).strip(),
        }

    # demand_composition (optional — Phase 6 named-driver attribution). Tolerant:
    # malformed shapes degrade to None rather than rejecting the whole view.
    cleaned["demand_composition"] = _clean_demand_composition(view.get("demand_composition"))
    # margin_composition (optional — Phase 7 price/cost/mix bridge + competitive
    # basis for pricing). Same tolerance.
    cleaned["margin_composition"] = _clean_margin_composition(view.get("margin_composition"))

    return cleaned, None


# ---------------------------------------------------------------------------
# Industry selection
# ---------------------------------------------------------------------------

def select_active_industries(
    *,
    conn=None,
    limit: int | None = None,
) -> list[str]:
    """Return up to `limit` (default INDUSTRY_OUTLOOK_MAX_INDUSTRIES) industries
    most-represented in the LA's covered universe.

    Reads `analyst_research.industry`. If the column doesn't exist or is
    fully null (pre-backfill state), returns an empty list — the
    orchestrator will then no-op cleanly.
    """
    cap = limit or INDUSTRY_OUTLOOK_MAX_INDUSTRIES

    if conn is None:
        from ..db import get_engine

        eng = get_engine()
        with eng.connect() as c:
            return _select_active_industries_with_conn(c, cap)
    return _select_active_industries_with_conn(conn, cap)


def _select_active_industries_with_conn(conn, cap: int) -> list[str]:
    try:
        rows = conn.execute(text(f"""
            SELECT industry, COUNT(DISTINCT symbol) AS n
            FROM analyst_research
            WHERE industry IS NOT NULL AND industry != ''
            GROUP BY industry
            ORDER BY n DESC, industry ASC
            LIMIT {int(cap)}
        """)).fetchall()
    except Exception as e:
        log.warning("industry_outlook: select_active_industries failed: %s", e)
        return []

    out: list[str] = []
    for r in rows:
        ind = r[0]
        if ind:
            out.append(str(ind))
    return out


# ---------------------------------------------------------------------------
# Input gathering — pulls everything Haiku will see for one industry
# ---------------------------------------------------------------------------

# Dispatch from canonical industry-group → list of source-fetcher specs.
# Each spec is ("source_module", "function_name", positional_args, kwargs).
_SOURCE_DISPATCH: dict[str, list[tuple[str, str, tuple, dict]]] = {
    "Semiconductors & Semiconductor Equipment": [
        ("industry_assoc_rss", "fetch", ("SEMI",), {}),
        ("sellside_pdf_cache", "lookup", (), {"industries": ["semis", "AI hardware"]}),
    ],
    "Energy": [
        ("eia_client", "fetch_oil_outlook", (), {}),
        ("eia_client", "fetch_natgas_outlook", (), {}),
        ("sellside_pdf_cache", "lookup", (), {"industries": ["energy"]}),
    ],
    "Utilities": [
        ("eia_client", "fetch_electricity_outlook", (), {}),
    ],
    "Health Care Equipment & Services": [
        ("cms_client", "fetch_nhe_projections", (), {}),
        ("industry_assoc_rss", "fetch", ("AHA",), {}),
    ],
    "Pharmaceuticals, Biotechnology & Life Sciences": [
        ("industry_assoc_rss", "fetch", ("PhRMA",), {}),
        ("sellside_pdf_cache", "lookup", (), {"industries": ["pharma", "GLP-1"]}),
    ],
    "Banks": [
        ("industry_assoc_rss", "fetch", ("ABA",), {}),
        ("sellside_pdf_cache", "lookup", (), {"industries": ["financials"]}),
    ],
    "Insurance": [
        ("sellside_pdf_cache", "lookup", (), {"industries": ["financials", "insurance"]}),
    ],
    "Diversified Financials": [
        ("industry_assoc_rss", "fetch", ("ABA",), {}),
        ("sellside_pdf_cache", "lookup", (), {"industries": ["financials"]}),
    ],
    "Real Estate": [
        ("hud_client", "fetch_starts_and_prices", (), {}),
        ("industry_assoc_rss", "fetch", ("NAR",), {}),
    ],
    "Telecommunication Services": [
        ("fcc_client", "fetch_recent_reports", (), {}),
        ("industry_assoc_rss", "fetch", ("CTIA",), {}),
    ],
    "Food, Beverage & Tobacco": [
        ("usda_client", "fetch_wasde", (), {}),
    ],
    "Household & Personal Products": [
        ("usda_client", "fetch_wasde", (), {}),
    ],
    "Materials": [
        ("usgs_client", "fetch_minerals_summary", (), {}),
    ],
    "Capital Goods": [
        ("usgs_client", "fetch_minerals_summary", (), {}),
        ("industry_assoc_rss", "fetch", ("AISC",), {}),
    ],
}


def gather_industry_inputs(industry: str, *, conn=None) -> dict[str, Any]:
    """Assemble the input pack passed to the Haiku synthesis call.

    Pulls:
    - top 5-10 covered companies (by company_profiles.market_cap)
    - their most-recent 10-K Item 1 ("Business") excerpts (capped 1500 chars each)
    - latest transcript_extractions per top company
    - dispatch-table source-client outputs (gov reports, association RSS, sell-side excerpts)
    - macro_outlook snapshot for cycle-position context

    All sub-fetches are wrapped — failures are captured in fetch_errors
    and synthesis runs on whatever was assembled.
    """
    if conn is None:
        from ..db import get_engine

        eng = get_engine()
        with eng.connect() as c:
            return _gather_with_conn(industry, c)
    return _gather_with_conn(industry, conn)


def _gather_with_conn(industry: str, conn) -> dict[str, Any]:
    out: dict[str, Any] = {
        "industry": industry,
        "as_of_date": _today_iso(),
        "companies": [],
        "filings_excerpts": {},
        "transcript_summaries": [],
        "gov_reports": [],
        "assoc_reports": [],
        "sellside_excerpts": [],
        "macro_snapshot": {},
        "real_economy": [],  # Phase 1 substrate: forward-demand indicators driving this industry
        "fetch_errors": [],
    }

    # Defensive: if conn arrives in a pre-aborted transaction state from
    # upstream, roll back so subsequent sub-queries can run. No-op when clean.
    try:
        conn.rollback()
    except Exception:
        pass

    # --- Top companies by market cap
    try:
        with conn.begin_nested():
            rows = conn.execute(text("""
                SELECT ar.symbol,
                       COALESCE(cp.market_cap, 0) AS mcap,
                       cp.sector,
                       cp.industry AS cp_industry
                FROM (
                  SELECT DISTINCT symbol FROM analyst_research WHERE industry = :ind
                ) ar
                LEFT JOIN company_profiles cp USING(symbol)
                ORDER BY mcap DESC
                LIMIT 10
            """), {"ind": industry}).fetchall()
            out["companies"] = [
                {
                    "symbol": r[0],
                    "market_cap": float(r[1] or 0),
                    "sector": r[2],
                    "se_industry": r[3],
                }
                for r in rows
                if r and r[0]
            ]
    except Exception as e:
        log.warning("industry_outlook gather companies failed for %s: %s", industry, e)
        out["fetch_errors"].append(f"companies:{e}")

    top_symbols = [c["symbol"] for c in out["companies"][:5]]

    # --- 10-K Item 1 excerpts
    if top_symbols:
        try:
            with conn.begin_nested():
                placeholders = ",".join(f":s{i}" for i in range(len(top_symbols)))
                params = {f"s{i}": s for i, s in enumerate(top_symbols)}
                rows = conn.execute(text(f"""
                    SELECT symbol, content
                    FROM company_docs
                    WHERE symbol IN ({placeholders})
                      AND doc_type LIKE '10-K%'
                    ORDER BY published_at DESC
                """), params).fetchall()
                seen: set[str] = set()
                for r in rows:
                    sym = r[0]
                    if sym in seen:
                        continue
                    content = (r[1] or "")[:1500]
                    if content.strip():
                        out["filings_excerpts"][sym] = content
                        seen.add(sym)
        except Exception as e:
            log.debug("industry_outlook gather filings failed: %s", e)
            out["fetch_errors"].append(f"filings:{e}")

    # --- Transcript summaries
    if top_symbols:
        try:
            with conn.begin_nested():
                placeholders = ",".join(f":s{i}" for i in range(len(top_symbols)))
                params = {f"s{i}": s for i, s in enumerate(top_symbols)}
                rows = conn.execute(text(f"""
                    SELECT symbol, summary_json
                    FROM transcript_extractions
                    WHERE symbol IN ({placeholders})
                    ORDER BY quarter_end DESC
                """), params).fetchall()
                seen_sym: set[str] = set()
                for r in rows:
                    sym = r[0]
                    if sym in seen_sym:
                        continue
                    seen_sym.add(sym)
                    try:
                        summ = json.loads(r[1]) if isinstance(r[1], str) else r[1]
                    except Exception:
                        summ = None
                    if summ:
                        out["transcript_summaries"].append({"symbol": sym, "summary": summ})
        except Exception as e:
            log.debug("industry_outlook gather transcripts failed: %s", e)
            out["fetch_errors"].append(f"transcripts:{e}")

    # --- Source-dispatch fetches (network calls — no DB transaction needed)
    for spec in _SOURCE_DISPATCH.get(industry, []):
        mod_name, fn_name, args, kwargs = spec
        try:
            mod = __import__(
                f"app.engines.industry_sources.{mod_name}", fromlist=[fn_name]
            )
            fn = getattr(mod, fn_name)
            result = fn(*args, **kwargs)
            if result and result.get("ok"):
                _route_source_result(out, mod_name, result)
            else:
                out["fetch_errors"].append(
                    f"{mod_name}.{fn_name}:{result.get('reason') if isinstance(result, dict) else 'no_ok'}"
                )
        except Exception as e:
            log.debug("industry_outlook source %s.%s failed: %s", mod_name, fn_name, e)
            out["fetch_errors"].append(f"{mod_name}.{fn_name}:{e}")

    # --- Macro snapshot from Phase 1
    try:
        with conn.begin_nested():
            mrows = conn.execute(text("""
                SELECT indicator, horizon, value, central_tendency_low, central_tendency_high, source, as_of_date
                FROM macro_outlook
                WHERE indicator IN ('real_gdp_yoy', 'cpi_yoy', 'fed_funds', 'ust_10y', 'recession_prob_12m', 'composite_leading_idx')
                ORDER BY as_of_date DESC
                LIMIT 50
            """)).fetchall()
            snap: dict[str, dict[str, Any]] = {}
            for r in mrows:
                ind = r[0]
                if ind in snap:
                    continue
                snap[ind] = {
                    "indicator": ind,
                    "horizon": r[1],
                    "value": float(r[2]) if r[2] is not None else None,
                    "central_tendency_low": float(r[3]) if r[3] is not None else None,
                    "central_tendency_high": float(r[4]) if r[4] is not None else None,
                    "source": r[5],
                    "as_of_date": r[6],
                }
            out["macro_snapshot"] = snap
    except Exception as e:
        log.debug("industry_outlook gather macro_snapshot failed: %s", e)
        out["fetch_errors"].append(f"macro_snapshot:{e}")

    # --- Real-economy forward-demand substrate (Phase 1). The INDEPENDENT
    #     activity-derived demand read the synthesis must anchor its
    #     demand_growth + demand/supply balance to (vs the GDP proxy alone).
    try:
        from . import real_economy_map
        out["real_economy"] = real_economy_map.drivers_with_values(industry, conn=conn)
    except Exception as e:
        log.debug("industry_outlook gather real_economy failed: %s", e)
        out["fetch_errors"].append(f"real_economy:{e}")

    # --- Real-economy COST substrate (Phase 7): the input-cost drivers the
    #     margin bridge must anchor its cost legs to.
    try:
        from . import real_economy_map as _rem
        out["real_cost"] = _rem.cost_drivers_with_values(industry, conn=conn)
    except Exception as e:
        log.debug("industry_outlook gather real_cost failed: %s", e)
        out["fetch_errors"].append(f"real_cost:{e}")

    return out


def _route_source_result(out: dict, mod_name: str, result: dict) -> None:
    """Route a source-client result into the right input bucket."""
    if mod_name in ("eia_client", "usda_client", "cms_client", "hud_client", "fcc_client", "usgs_client"):
        out["gov_reports"].append({"source": mod_name, "result": _trim_for_prompt(result)})
    elif mod_name == "industry_assoc_rss":
        out["assoc_reports"].append(_trim_for_prompt(result))
    elif mod_name == "sellside_pdf_cache":
        excerpts = result.get("excerpts") or []
        out["sellside_excerpts"].extend(excerpts)


def _trim_for_prompt(result: dict, *, max_chars: int = 4000) -> dict:
    """Cap arbitrary source-client payloads so a single noisy source can't blow the prompt."""
    s = json.dumps(result, default=str)
    if len(s) <= max_chars:
        return result
    # Best-effort: drop large nested arrays.
    trimmed = {k: v for k, v in result.items()}
    for key in ("rows", "items", "summaries", "report_summaries"):
        if isinstance(trimmed.get(key), list) and len(trimmed[key]) > 5:
            trimmed[key] = trimmed[key][:5]
    return trimmed


# ---------------------------------------------------------------------------
# Synthesis call
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are a forward demand/supply analyst for a single GICS industry-group.
You reason like a discretionary hedge-fund analyst: from where END-DEMAND is going,
to how SUPPLY responds, to the balance between them, to pricing power, to margins —
and to where this forward read DIVERGES from where the Street (consensus) is positioned.

You are given an evidence packet: a `real_economy_substrate` (INDEPENDENT
forward-demand indicators derived from economic activity — capacity utilization,
orders/backlog, inventory-to-sales, freight, vehicle SAAR, housing starts, etc.),
a `real_cost_substrate` (INDEPENDENT input-cost indicators — PPI/commodities,
metals, wages/ECI, import prices, oil — for the margin bridge),
plus top companies, 10-K Item 1 excerpts, transcript summaries, government/association
reports, and a macro snapshot. Produce a structured view via `submit_industry_view`.

REASONING CHAIN (do this in order):
1. DEMAND DRIVERS — anchor demand_growth to the `real_economy_substrate`, NOT the GDP
   proxy alone. For each indicator that materially drives this industry, record it in
   `demand_drivers` with {indicator (use the substrate's `indicator` key verbatim),
   current_value, direction ("+"/"-"), contribution ("strong"/"moderate"/"weak"),
   rationale}. demand_growth_12m / demand_growth_3y MUST be justified by these drivers.
   If the substrate is empty, fall back to the macro snapshot + filings and say so in
   the rationale (lower confidence_score).
1b. DEMAND COMPOSITION — `demand_composition`: decompose the industry's forward demand into
   2-4 named END-MARKETS (the actual demand POOLS, NOT macro indicators — e.g. for
   Semiconductors: "AI/HPC + HBM", "consumer/PC/handset", "auto/industrial"; for Autos:
   "new-vehicle units", "Pro/commercial + services", "EV"). For each component record
   {name, share_pct (approximate % of industry demand, they need not sum to exactly 100),
   growth (its OWN growth as a decimal fraction), trend (e.g. "supply-short" | "accelerating"
   | "stable" | "digesting" | "declining"), consensus_gap (one phrase ONLY when the Street
   mis-weights this pool, else omit)}. Add `swing_factor`: the one thing that tips the mix.
   This makes the headline demand number CAUSAL rather than a bare aggregate — e.g.
   "+14% fab output is ~65% AI/HBM at +30% (supply-short) vs ~35% non-AI digesting." The
   variant (step 6) is USUALLY about which named end-market the Street is mis-weighting,
   not the aggregate. Omit `demand_composition` entirely if you cannot decompose with
   any confidence — do not invent shares.
2. SUPPLY RESPONSE — `supply_response`: tightening | balanced | loosening. Read capacity
   utilization, capex/orders, announced additions. High utilization + flat capex →
   tightening; oversupply / capex boom → loosening.
3. DEMAND/SUPPLY BALANCE — `demand_supply_balance` in [-1, +1]: + = demand outruns
   supply (short market, pricing power); - = oversupply. This is the alpha variable.
4. PRICING POWER — `pricing_power`: strong | neutral | weak, derived from the balance +
   inventory-to-sales (high inv/sales → discounting → weak).
5. MARGIN DIRECTION — `margin_direction`: expanding | stable | compressing (pricing power
   vs input-cost drivers).
5b. MARGIN COMPOSITION — `margin_composition`: decompose the margin move into a named price/
   cost/mix BRIDGE (2-4 legs). Use the `real_cost_substrate` (PPI, metals, wages/ECI, import
   prices, oil) for the COST legs and pricing/mix for the price legs. Each leg:
   {driver (e.g. "ASP/pricing", "metals input cost", "wage inflation", "AI mix shift"),
   contribution_bps (signed, +tailwind/−headwind, approximate), direction (tailwind|headwind),
   mechanism, competitive_basis (ONLY on the price/pricing leg: WHY they can or can't hold price —
   concentration, switching costs, entrant threat, rational oligopoly — drawn from the filings/
   transcripts in the packet)}. Also set `pricing_power_basis` (the competitive reason behind your
   `pricing_power` call) and `variant_vs_consensus` (where your margin PATH differs from the
   Street's EPS-embedded margins). Example bridge: "+200bps op-margin = ASP +250bps tailwind
   (AI mix, supply-short low-rivalry) − wafer/packaging cost −80bps headwind + opex leverage
   +30bps". Omit `margin_composition` entirely if you can't decompose with confidence.
6. VARIANT VS CONSENSUS — `variant_vs_consensus`: {has_variant (bool), claim (one sentence:
   where your forward-demand read DIFFERS from where the Street is positioned), evidence
   (the substrate indicator(s) that support it)}. Set has_variant=false if your read simply
   agrees with consensus — do NOT manufacture a variant. The strongest views name a real
   divergence (e.g. "SAAR rolling over while consensus models flat units").

ALSO: cycle_position (early_expansion | mid_expansion | late_expansion | recession |
recovery); 1-5 catalysts (named, horizon_months, sign); 1-5 risks (named, severity);
regulatory_pressure (low|medium|high|severe); confidence_score (how much grounding you had).
Be calibrated, not promotional. Keep names concrete and quotable.
ALWAYS emit ALL required fields, even on a long response: `catalysts` (1-5), `risks` (1-5), AND
`confidence_score` (0-1) — these are the ones most often forgotten at the end. `demand_composition`
is optional: if the response is getting long, keep it terse (2-3 components) or omit it, but NEVER
drop a required field to make room for it. End your output by double-checking `confidence_score` is set.

NUMERIC OUTPUT FORMAT (CRITICAL):
- `demand_growth_12m`, `demand_growth_3y`, `supply_growth_3y` MUST be decimal fractions, NOT percentages.
- Example: 5% growth → `0.05` (NOT `5`); -2% → `-0.02`. Range typically `-0.20`..`+0.30`.
- `demand_supply_balance` is a fraction in [-1, +1].

EXAMPLE OUTPUT (for "Automobiles & Components"):
{
  "cycle_position": "late_expansion",
  "demand_growth_12m": -0.03,
  "demand_growth_3y": 0.01,
  "supply_growth_3y": 0.02,
  "demand_drivers": [
    {"indicator": "auto_saar", "current_value": 15.4, "direction": "-", "contribution": "strong",
     "rationale": "light-vehicle SAAR rolling over from 16.2 → unit demand softening into 2026"},
    {"indicator": "retail_inv_to_sales", "current_value": 1.42, "direction": "-", "contribution": "moderate",
     "rationale": "dealer inventory rebuild → incentive/discount pressure on ASPs"}
  ],
  "demand_composition": {
    "headline_growth": -0.03,
    "components": [
      {"name": "New-vehicle units (ICE)", "share_pct": 70, "growth": -0.05, "trend": "declining",
       "consensus_gap": "Street models flat-to-up SAAR; affordability ceiling caps units"},
      {"name": "Pro / commercial + services", "share_pct": 18, "growth": 0.08, "trend": "accelerating"},
      {"name": "EV", "share_pct": 12, "growth": -0.02, "trend": "digesting"}
    ],
    "swing_factor": "services/commercial attach offsets unit softness; EV incentive war is the downside tip"
  },
  "supply_response": "loosening",
  "demand_supply_balance": -0.35,
  "pricing_power": "weak",
  "margin_direction": "compressing",
  "margin_composition": {
    "bridge": [
      {"driver": "Incentives / ASP", "contribution_bps": -180, "direction": "headwind",
       "mechanism": "rising dealer inventory forces incentives → net pricing erosion",
       "competitive_basis": "low concentration + EV entrants → no pricing discipline; weak switching costs"},
      {"driver": "Metals / input cost", "contribution_bps": -40, "direction": "headwind",
       "mechanism": "steel/aluminum still elevated vs pre-cycle"},
      {"driver": "Mix / fixed-cost leverage", "contribution_bps": 60, "direction": "tailwind",
       "mechanism": "truck/SUV mix + plant utilization partially offsets"}
    ],
    "pricing_power_basis": "fragmented market + EV new entrants → little pricing discipline",
    "variant_vs_consensus": "Street models stable incentives; we see margin compression from a price war the comps don't yet reflect"
  },
  "variant_vs_consensus": {
    "has_variant": true,
    "claim": "Unit demand is rolling over while consensus still models flat-to-up SAAR and stable incentives.",
    "evidence": "auto_saar falling + retail inventory-to-sales rising"
  },
  "regulatory_pressure": "medium",
  "catalysts": [
    {"name": "EV price war / incentive escalation", "horizon_months": 12, "sign": "negative"}
  ],
  "risks": [
    {"name": "Affordability ceiling caps unit demand", "severity": "high"}
  ],
  "confidence_score": 0.71
}
"""


_TOOL_SCHEMA = {
    "name": "submit_industry_view",
    "description": (
        "Submit the synthesized top-down industry view. All fields except "
        "demand_growth_12m / demand_growth_3y / supply_growth_3y are required."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "cycle_position": {
                "type": "string",
                "enum": [
                    "early_expansion",
                    "mid_expansion",
                    "late_expansion",
                    "recession",
                    "recovery",
                ],
            },
            "demand_growth_12m": {"type": "number"},
            "demand_growth_3y": {"type": "number"},
            "supply_growth_3y": {"type": "number"},
            # ── Phase 2: forward demand/supply-balance chain ──
            "demand_drivers": {
                "type": "array",
                "maxItems": 6,
                "items": {
                    "type": "object",
                    "properties": {
                        "indicator": {"type": "string"},
                        "current_value": {"type": "number"},
                        "direction": {"type": "string", "enum": ["+", "-"]},
                        "contribution": {"type": "string", "enum": ["strong", "moderate", "weak"]},
                        "rationale": {"type": "string"},
                    },
                    "required": ["indicator", "rationale"],
                },
            },
            "supply_response": {"type": "string", "enum": ["tightening", "balanced", "loosening"]},
            "demand_supply_balance": {"type": "number", "minimum": -1.0, "maximum": 1.0},
            "pricing_power": {"type": "string", "enum": ["strong", "neutral", "weak"]},
            "margin_direction": {"type": "string", "enum": ["expanding", "stable", "compressing"]},
            "variant_vs_consensus": {
                "type": "object",
                "properties": {
                    "has_variant": {"type": "boolean"},
                    "claim": {"type": "string"},
                    "evidence": {"type": "string"},
                },
                "required": ["has_variant"],
            },
            # ── Phase 6: named-driver decomposition of the headline demand ──
            "demand_composition": {
                "type": "object",
                "description": (
                    "The headline demand decomposed into 2-4 named END-MARKETS (demand "
                    "pools, not macro indicators). Omit entirely if you cannot decompose."
                ),
                "properties": {
                    "headline_growth": {"type": "number"},
                    "components": {
                        "type": "array",
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "share_pct": {"type": "number", "minimum": 0, "maximum": 100},
                                "growth": {"type": "number"},
                                "trend": {"type": "string"},
                                "consensus_gap": {"type": "string"},
                            },
                            "required": ["name"],
                        },
                    },
                    "swing_factor": {"type": "string"},
                },
                "required": ["components"],
            },
            # ── Phase 7: margin bridge (price/cost/mix) + competitive basis ──
            "margin_composition": {
                "type": "object",
                "description": (
                    "The margin move decomposed into a named price/cost/mix bridge. "
                    "competitive_basis on the price leg is where competition enters. "
                    "Omit entirely if you cannot decompose."
                ),
                "properties": {
                    "bridge": {
                        "type": "array",
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "properties": {
                                "driver": {"type": "string"},
                                "contribution_bps": {"type": "number"},
                                "direction": {"type": "string", "enum": ["tailwind", "headwind", "neutral"]},
                                "mechanism": {"type": "string"},
                                "competitive_basis": {"type": "string"},
                            },
                            "required": ["driver"],
                        },
                    },
                    "pricing_power_basis": {"type": "string"},
                    "variant_vs_consensus": {"type": "string"},
                },
                "required": ["bridge"],
            },
            "regulatory_pressure": {
                "type": "string",
                "enum": ["low", "medium", "high", "severe"],
            },
            "catalysts": {
                "type": "array",
                "minItems": 1,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "horizon_months": {"type": "integer", "minimum": 0, "maximum": 36},
                        "sign": {"type": "string", "enum": ["positive", "negative"]},
                    },
                    "required": ["name", "horizon_months", "sign"],
                },
            },
            "risks": {
                "type": "array",
                "minItems": 1,
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "severity": {
                            "type": "string",
                            "enum": ["low", "medium", "high", "severe"],
                        },
                    },
                    "required": ["name", "severity"],
                },
            },
            "confidence_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        },
        "required": [
            "cycle_position",
            "regulatory_pressure",
            "catalysts",
            "risks",
            "confidence_score",
        ],
    },
}


def _build_user_message(industry: str, inputs: dict[str, Any]) -> str:
    """Render the per-industry input pack as a prompt-ready string."""
    payload = {
        "industry": industry,
        "as_of_date": inputs.get("as_of_date"),
        "macro_snapshot": inputs.get("macro_snapshot") or {},
        "real_economy_substrate": inputs.get("real_economy") or [],
        "real_cost_substrate": inputs.get("real_cost") or [],
        "companies": inputs.get("companies") or [],
        "filings_excerpts": inputs.get("filings_excerpts") or {},
        "transcript_summaries": inputs.get("transcript_summaries") or [],
        "gov_reports": inputs.get("gov_reports") or [],
        "assoc_reports": inputs.get("assoc_reports") or [],
        "sellside_excerpts": inputs.get("sellside_excerpts") or [],
        "fetch_errors": inputs.get("fetch_errors") or [],
    }
    return (
        f"Synthesize an industry view for: {industry}\n\n"
        f"Evidence packet (JSON):\n{json.dumps(payload, default=str)}\n"
    )


def synthesize_industry_view(
    industry: str,
    inputs: dict[str, Any],
    *,
    model: str | None = None,
    client: Any | None = None,
) -> dict[str, Any]:
    """Make a single Haiku call. Validate. Return view + cost telemetry.

    Returns:
        On success: {"ok": True, "view": dict, "haiku_cost_usd": float,
                     "haiku_input_tokens": int, "haiku_output_tokens": int,
                     "raw_usage": dict, "sources": dict}
        On failure: {"ok": False, "reason": str, "haiku_cost_usd": float,
                     "haiku_input_tokens": int, "haiku_output_tokens": int,
                     "raw_usage": dict}
    Never raises.
    """
    use_model = model or INDUSTRY_OUTLOOK_HAIKU_MODEL

    if client is None:
        try:
            import anthropic
        except Exception as e:
            log.warning("industry_outlook: anthropic SDK missing: %s", e)
            return {
                "ok": False,
                "reason": "anthropic_sdk_missing",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            return {
                "ok": False,
                "reason": "anthropic_api_key_missing",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }
        try:
            client = anthropic.Anthropic(api_key=api_key, timeout=60.0)
        except Exception as e:
            return {
                "ok": False,
                "reason": f"anthropic_client_init:{e}",
                "haiku_cost_usd": 0.0,
                "haiku_input_tokens": 0,
                "haiku_output_tokens": 0,
                "raw_usage": {},
            }

    user_msg = _build_user_message(industry, inputs)

    if INDUSTRY_OUTLOOK_HAIKU_CACHE_ENABLED:
        system_arg: Any = [
            {"type": "text", "text": _SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ]
        tool_arg = dict(_TOOL_SCHEMA)
        tool_arg["cache_control"] = {"type": "ephemeral"}
        tools_arg = [tool_arg]
    else:
        system_arg = _SYSTEM_PROMPT
        tools_arg = [_TOOL_SCHEMA]

    try:
        response = client.messages.create(
            model=use_model,
            max_tokens=1500,
            system=system_arg,
            tools=tools_arg,
            tool_choice={"type": "tool", "name": "submit_industry_view"},
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        log.warning("industry_outlook synthesize %s api error: %s", industry, e)
        return {
            "ok": False,
            "reason": f"api_error:{e}",
            "haiku_cost_usd": 0.0,
            "haiku_input_tokens": 0,
            "haiku_output_tokens": 0,
            "raw_usage": {},
        }

    raw_view: dict[str, Any] = {}
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", "") == "tool_use":
            raw_view = dict(getattr(block, "input", {}) or {})
            break

    usage_obj = getattr(response, "usage", None)
    in_t = int(getattr(usage_obj, "input_tokens", 0) or 0)
    out_t = int(getattr(usage_obj, "output_tokens", 0) or 0)
    cr_t = int(getattr(usage_obj, "cache_read_input_tokens", 0) or 0)
    cc_t = int(getattr(usage_obj, "cache_creation_input_tokens", 0) or 0)
    cost_usd = (
        in_t * _PRICE_INPUT
        + out_t * _PRICE_OUTPUT
        + cr_t * _PRICE_CACHE_READ
        + cc_t * _PRICE_CACHE_CREATE
    ) / 1_000_000.0
    raw_usage = {
        "input_tokens": in_t,
        "output_tokens": out_t,
        "cache_read_input_tokens": cr_t,
        "cache_creation_input_tokens": cc_t,
    }

    if not raw_view:
        return {
            "ok": False,
            "reason": "no_tool_use_block",
            "haiku_cost_usd": cost_usd,
            "haiku_input_tokens": in_t,
            "haiku_output_tokens": out_t,
            "raw_usage": raw_usage,
        }

    cleaned, err = _validate_industry_view_schema(raw_view)
    if cleaned is None:
        log.warning("industry_outlook %s schema invalid: %s; raw=%s", industry, err, raw_view)
        return {
            "ok": False,
            "reason": f"schema_invalid:{err}",
            "haiku_cost_usd": cost_usd,
            "haiku_input_tokens": in_t,
            "haiku_output_tokens": out_t,
            "raw_usage": raw_usage,
        }

    # Soft grounding telemetry (Phase 2): when substrate indicators were
    # supplied, did the model actually cite at least one in demand_drivers?
    # Non-blocking — informs whether to tighten the gate / escalate the model.
    try:
        sub_inds = {d.get("indicator") for d in (inputs.get("real_economy") or [])}
        cited = {d.get("indicator") for d in (cleaned.get("demand_drivers") or [])}
        if sub_inds and not (sub_inds & cited):
            log.info(
                "industry_outlook %s: demand_drivers cited none of %d supplied substrate indicators",
                industry, len(sub_inds),
            )
    except Exception:
        pass

    return {
        "ok": True,
        "view": cleaned,
        "haiku_cost_usd": cost_usd,
        "haiku_input_tokens": in_t,
        "haiku_output_tokens": out_t,
        "raw_usage": raw_usage,
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist_industry_outlook_row(
    *,
    industry: str,
    as_of_date: str,
    view: dict[str, Any],
    sources: dict[str, Any],
    haiku_cost_usd: float,
    haiku_input_tokens: int,
    haiku_output_tokens: int,
    conn,
) -> bool:
    """Idempotent upsert on the (as_of_date, industry) PK. Never raises."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    params = {
        "as_of": as_of_date,
        "ind": industry,
        "cp": view["cycle_position"],
        "dg12": view.get("demand_growth_12m"),
        "dg3y": view.get("demand_growth_3y"),
        "sg3y": view.get("supply_growth_3y"),
        "rp": view["regulatory_pressure"],
        "cats": json.dumps(view["catalysts"]),
        "risks": json.dumps(view["risks"]),
        "conf": float(view["confidence_score"]),
        "src": json.dumps(sources or {}, default=str),
        "cost": float(haiku_cost_usd),
        "in_t": int(haiku_input_tokens),
        "out_t": int(haiku_output_tokens),
        # Phase 2 forward demand/supply-balance fields (nullable)
        "dd": json.dumps(view["demand_drivers"]) if view.get("demand_drivers") is not None else None,
        "sr": view.get("supply_response"),
        "dsb": view.get("demand_supply_balance"),
        "pp": view.get("pricing_power"),
        "md": view.get("margin_direction"),
        "vc": json.dumps(view["variant_vs_consensus"]) if view.get("variant_vs_consensus") is not None else None,
        # Phase 6 demand-composition (named-driver attribution, nullable)
        "dcomp": json.dumps(view["demand_composition"]) if view.get("demand_composition") is not None else None,
        # Phase 7 margin-composition (price/cost/mix bridge + competitive basis, nullable)
        "mcomp": json.dumps(view["margin_composition"]) if view.get("margin_composition") is not None else None,
    }
    try:
        if is_sqlite:
            conn.execute(text("""
                INSERT INTO industry_outlook
                  (as_of_date, industry, cycle_position,
                   demand_growth_12m, demand_growth_3y, supply_growth_3y,
                   regulatory_pressure, catalysts_json, risks_json,
                   confidence_score, sources_json,
                   haiku_cost_usd, haiku_input_tokens, haiku_output_tokens,
                   demand_drivers_json, supply_response, demand_supply_balance,
                   pricing_power, margin_direction, variant_vs_consensus_json,
                   demand_composition_json, margin_composition_json)
                VALUES (:as_of, :ind, :cp,
                        :dg12, :dg3y, :sg3y,
                        :rp, :cats, :risks,
                        :conf, :src,
                        :cost, :in_t, :out_t,
                        :dd, :sr, :dsb, :pp, :md, :vc,
                        :dcomp, :mcomp)
                ON CONFLICT(as_of_date, industry)
                DO UPDATE SET
                  cycle_position        = excluded.cycle_position,
                  demand_growth_12m     = excluded.demand_growth_12m,
                  demand_growth_3y      = excluded.demand_growth_3y,
                  supply_growth_3y      = excluded.supply_growth_3y,
                  regulatory_pressure   = excluded.regulatory_pressure,
                  catalysts_json        = excluded.catalysts_json,
                  risks_json            = excluded.risks_json,
                  confidence_score      = excluded.confidence_score,
                  sources_json          = excluded.sources_json,
                  haiku_cost_usd        = excluded.haiku_cost_usd,
                  haiku_input_tokens    = excluded.haiku_input_tokens,
                  haiku_output_tokens   = excluded.haiku_output_tokens,
                  demand_drivers_json   = excluded.demand_drivers_json,
                  supply_response       = excluded.supply_response,
                  demand_supply_balance = excluded.demand_supply_balance,
                  pricing_power         = excluded.pricing_power,
                  margin_direction      = excluded.margin_direction,
                  variant_vs_consensus_json = excluded.variant_vs_consensus_json,
                  demand_composition_json = excluded.demand_composition_json,
                  margin_composition_json = excluded.margin_composition_json,
                  ingested_at           = CURRENT_TIMESTAMP
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO industry_outlook
                  (as_of_date, industry, cycle_position,
                   demand_growth_12m, demand_growth_3y, supply_growth_3y,
                   regulatory_pressure, catalysts_json, risks_json,
                   confidence_score, sources_json,
                   haiku_cost_usd, haiku_input_tokens, haiku_output_tokens,
                   demand_drivers_json, supply_response, demand_supply_balance,
                   pricing_power, margin_direction, variant_vs_consensus_json,
                   demand_composition_json, margin_composition_json)
                VALUES (:as_of, :ind, :cp,
                        :dg12, :dg3y, :sg3y,
                        :rp, CAST(:cats AS jsonb), CAST(:risks AS jsonb),
                        :conf, CAST(:src AS jsonb),
                        :cost, :in_t, :out_t,
                        CAST(:dd AS jsonb), :sr, :dsb, :pp, :md, CAST(:vc AS jsonb),
                        CAST(:dcomp AS jsonb), CAST(:mcomp AS jsonb))
                ON CONFLICT (as_of_date, industry)
                DO UPDATE SET
                  cycle_position        = EXCLUDED.cycle_position,
                  demand_growth_12m     = EXCLUDED.demand_growth_12m,
                  demand_growth_3y      = EXCLUDED.demand_growth_3y,
                  supply_growth_3y      = EXCLUDED.supply_growth_3y,
                  regulatory_pressure   = EXCLUDED.regulatory_pressure,
                  catalysts_json        = EXCLUDED.catalysts_json,
                  risks_json            = EXCLUDED.risks_json,
                  confidence_score      = EXCLUDED.confidence_score,
                  sources_json          = EXCLUDED.sources_json,
                  haiku_cost_usd        = EXCLUDED.haiku_cost_usd,
                  haiku_input_tokens    = EXCLUDED.haiku_input_tokens,
                  haiku_output_tokens   = EXCLUDED.haiku_output_tokens,
                  demand_drivers_json   = EXCLUDED.demand_drivers_json,
                  supply_response       = EXCLUDED.supply_response,
                  demand_supply_balance = EXCLUDED.demand_supply_balance,
                  pricing_power         = EXCLUDED.pricing_power,
                  margin_direction      = EXCLUDED.margin_direction,
                  variant_vs_consensus_json = EXCLUDED.variant_vs_consensus_json,
                  demand_composition_json = EXCLUDED.demand_composition_json,
                  margin_composition_json = EXCLUDED.margin_composition_json,
                  ingested_at           = now()
            """), params)
        try:
            conn.commit()
        except Exception:
            pass
        return True
    except Exception as e:
        log.warning("industry_outlook persist %s/%s failed: %s", industry, as_of_date, e)
        return False


def _start_run_log(run_id: str, *, conn) -> None:
    try:
        conn.execute(text("""
            INSERT INTO industry_outlook_run_log
              (run_id, started_at)
            VALUES (:run_id, :started_at)
        """), {"run_id": run_id, "started_at": _utc_iso()})
        try:
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        log.debug("industry_outlook _start_run_log failed: %s", e)


def _finish_run_log(
    run_id: str,
    *,
    industries_attempted: int,
    industries_succeeded: int,
    total_cost_usd: float,
    error_summary: str,
    conn,
) -> None:
    try:
        conn.execute(text("""
            UPDATE industry_outlook_run_log
            SET finished_at = :finished_at,
                industries_attempted = :att,
                industries_succeeded = :ok,
                total_cost_usd = :cost,
                error_summary = :err
            WHERE run_id = :run_id
        """), {
            "run_id": run_id,
            "finished_at": _utc_iso(),
            "att": int(industries_attempted),
            "ok": int(industries_succeeded),
            "cost": float(total_cost_usd),
            "err": (error_summary or "")[:1000],
        })
        try:
            conn.commit()
        except Exception:
            pass
    except Exception as e:
        log.debug("industry_outlook _finish_run_log failed: %s", e)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def refresh_industry_outlook(
    *,
    run_id: str | None = None,
    force_industries: list[str] | None = None,
    client: Any | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Run the quarterly industry-outlook refresh.

    Flag-gated: returns `skipped=True` immediately when
    INDUSTRY_OUTLOOK_ENABLED is false. No DB writes, no Haiku calls.

    Returns:
        {"ok": bool, "skipped"?: bool, "rows_written": int,
         "industries_attempted": int, "industries_succeeded": int,
         "total_cost_usd": float, "errors": [...], "run_id": str}
    """
    if not INDUSTRY_OUTLOOK_ENABLED:
        return {
            "ok": True,
            "skipped": True,
            "reason": "feature_disabled",
            "rows_written": 0,
            "industries_attempted": 0,
            "industries_succeeded": 0,
            "total_cost_usd": 0.0,
            "errors": [],
            "run_id": "",
        }

    rid = run_id or f"run_{int(time.time())}_{uuid.uuid4().hex[:8]}"
    from ..db import get_engine

    eng = get_engine()
    with eng.connect() as conn:
        _start_run_log(rid, conn=conn)

        if force_industries is not None:
            industries = list(force_industries)
        else:
            industries = select_active_industries(conn=conn)

        rows_written = 0
        succeeded = 0
        errors: list[str] = []
        cumulative_cost = 0.0
        attempted = 0

        for industry in industries:
            attempted += 1

            if cumulative_cost >= INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD:
                msg = (
                    f"budget_exceeded:{cumulative_cost:.2f}>="
                    f"{INDUSTRY_OUTLOOK_QUARTERLY_BUDGET_USD:.2f}; "
                    f"halting before {industry}"
                )
                log.warning("industry_outlook %s", msg)
                errors.append(msg)
                attempted -= 1  # we never attempted this one
                break

            try:
                inputs = _gather_with_conn(industry, conn)
            except Exception as e:
                log.warning("industry_outlook gather %s failed: %s", industry, e)
                errors.append(f"{industry}:gather:{e}")
                continue

            result = synthesize_industry_view(
                industry, inputs, model=model, client=client
            )
            cumulative_cost += float(result.get("haiku_cost_usd") or 0.0)

            if not result.get("ok"):
                errors.append(f"{industry}:{result.get('reason')}")
                continue

            sources_summary = {
                "fetch_errors": inputs.get("fetch_errors") or [],
                "company_count": len(inputs.get("companies") or []),
                "transcript_count": len(inputs.get("transcript_summaries") or []),
                "gov_reports": [g.get("source") for g in (inputs.get("gov_reports") or [])],
                "assoc_reports": len(inputs.get("assoc_reports") or []),
                "sellside_excerpts": len(inputs.get("sellside_excerpts") or []),
                "macro_snapshot_indicators": list((inputs.get("macro_snapshot") or {}).keys()),
            }

            ok = _persist_industry_outlook_row(
                industry=industry,
                as_of_date=inputs.get("as_of_date") or _today_iso(),
                view=result["view"],
                sources=sources_summary,
                haiku_cost_usd=float(result.get("haiku_cost_usd") or 0.0),
                haiku_input_tokens=int(result.get("haiku_input_tokens") or 0),
                haiku_output_tokens=int(result.get("haiku_output_tokens") or 0),
                conn=conn,
            )
            if ok:
                rows_written += 1
                succeeded += 1
            else:
                errors.append(f"{industry}:persist_failed")

        _finish_run_log(
            rid,
            industries_attempted=attempted,
            industries_succeeded=succeeded,
            total_cost_usd=cumulative_cost,
            error_summary="; ".join(errors),
            conn=conn,
        )

    return {
        "ok": True,
        "rows_written": rows_written,
        "industries_attempted": attempted,
        "industries_succeeded": succeeded,
        "total_cost_usd": cumulative_cost,
        "errors": errors,
        "run_id": rid,
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today_iso() -> str:
    return datetime.now(tz=timezone.utc).date().isoformat()


def _utc_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()
