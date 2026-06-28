"""Top-down briefing block (Phase 6 of the top-down stack).

Single source of truth for the formatted top-down context that gets
injected into the Lead Analyst's initial briefing AND the quant
briefing's macro section. Reads from:
  - macro_outlook (Phase 1)
  - industry_outlook (Phase 2)
  - sector_strategy (Phase 4)
  - theme_cascade + theme_industry_impact (Phase 5)

Single env-var off-switch: TOP_DOWN_BRIEFING_ENABLED=false reverts
both call sites to legacy LA behavior. Default OFF until you flip
it after the underlying tables have data.

Token discipline: the rendered block is capped at ~1500 tokens via
list trimming so it doesn't dominate the LA's input window.
"""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)

TOP_DOWN_BRIEFING_ENABLED = os.getenv(
    "TOP_DOWN_BRIEFING_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Phase D — news_monitor in-context awareness. Separate kill switch from
# the Phase C refresh trigger (TRIGGER_NEWS_EVENTS_ENABLED). Default OFF
# until the news pipeline has been validated end-to-end.
NEWS_MONITOR_BRIEFING_ENABLED = os.getenv(
    "NEWS_MONITOR_BRIEFING_ENABLED", "0"
).lower() in ("1", "true", "yes")
NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS = int(
    os.getenv("NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS", "72")
)
NEWS_MONITOR_BRIEFING_MAX_EVENTS = int(
    os.getenv("NEWS_MONITOR_BRIEFING_MAX_EVENTS", "5")
)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def build_top_down_block(
    *,
    symbol: str,
    sector: str | None,
    industry: str | None,
    conn=None,
) -> str:
    """Return the formatted top-down briefing block.

    Empty string when the feature is disabled OR when none of the
    underlying tables have rows for this symbol's sector/industry.
    Subsections are dropped silently when their source is empty —
    no scaffolding shown for missing data.
    """
    if not TOP_DOWN_BRIEFING_ENABLED:
        return ""

    if conn is None:
        from ..db import get_engine
        eng = get_engine()
        with eng.connect() as c:
            return _build_with_conn(symbol=symbol, sector=sector, industry=industry, conn=c)
    return _build_with_conn(symbol=symbol, sector=sector, industry=industry, conn=conn)


def _build_with_conn(*, symbol: str, sector: str | None,
                     industry: str | None, conn) -> str:
    # If the caller didn't pass an industry, look it up via
    # analyst_research.industry. Falls through to None on any failure.
    if not industry and symbol:
        try:
            row = conn.execute(text("""
                SELECT industry FROM analyst_research
                WHERE symbol = :s AND industry IS NOT NULL
                ORDER BY run_ts DESC LIMIT 1
            """), {"s": symbol}).fetchone()
            if row and row[0]:
                industry = row[0]
        except Exception:
            pass

    sections: list[str] = []

    macro_block = _macro_section(conn)
    if macro_block:
        sections.append(macro_block)

    industry_block = _industry_section(industry, conn) if industry else ""
    if industry_block:
        sections.append(industry_block)

    sector_block = _sector_section(sector, conn) if sector else ""
    if sector_block:
        sections.append(sector_block)

    themes_block = _themes_section(industry, conn) if industry else ""
    if themes_block:
        sections.append(themes_block)

    # Phase D — news_monitor recent material events. Additive only, gated by
    # its own kill switch, and isolated in a try so a failure here cannot
    # break the surrounding 4 subsections.
    if NEWS_MONITOR_BRIEFING_ENABLED and symbol:
        try:
            news_block = _render_recent_events_section(symbol, conn=conn)
        except Exception as e:  # noqa: BLE001
            log.warning("recent_events_section failed for %s: %s", symbol, e)
            news_block = ""
        if news_block:
            sections.append(news_block)

    if not sections:
        return ""

    header = (
        f"## MACRO + INDUSTRY CONTEXT\n"
        f"_Top-down view as of {_today_iso()}. Use this to anchor regime "
        f"calls, terminal-growth assumptions, and variant_perception. "
        f"Cite specific elements when they sharpen your view; ignore "
        f"otherwise._"
    )
    return header + "\n\n" + "\n\n".join(sections)


# ---------------------------------------------------------------------------
# Subsection builders
# ---------------------------------------------------------------------------

def _macro_section(conn) -> str:
    """Render a 5-7 line macro snapshot block."""
    try:
        rows = conn.execute(text("""
            SELECT indicator, horizon, value, central_tendency_low, central_tendency_high,
                   source, as_of_date
            FROM macro_outlook
            WHERE indicator IN ('real_gdp_yoy', 'cpi_yoy', 'fed_funds', 'ust_10y',
                                'ust_3m', 'unemployment', 'recession_prob_12m',
                                'composite_leading_idx')
            ORDER BY as_of_date DESC
            LIMIT 60
        """)).fetchall()
    except Exception:
        return ""
    if not rows:
        return ""

    latest: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r[0] in latest:
            continue
        latest[r[0]] = {
            "value": float(r[2]) if r[2] is not None else None,
            "low": float(r[3]) if r[3] is not None else None,
            "high": float(r[4]) if r[4] is not None else None,
            "source": r[5],
            "as_of_date": r[6],
        }

    lines = ["### MACRO ENVIRONMENT"]
    # Round macro values for readability; None-safe (a missing value falls
    # back to its raw repr rather than throwing and dropping the whole block).
    def _r(x, nd=1):
        return f"{x:.{nd}f}" if isinstance(x, (int, float)) else f"{x}"

    if "real_gdp_yoy" in latest:
        v = latest["real_gdp_yoy"]
        if v["low"] is not None and v["high"] is not None:
            lines.append(f"- Real GDP YoY: {_r(v['value'])}% (FOMC SEP central tendency {_r(v['low'])}% - {_r(v['high'])}%)")
        else:
            lines.append(f"- Real GDP YoY: {_r(v['value'])}%")
    if "cpi_yoy" in latest:
        lines.append(f"- CPI YoY: {_r(latest['cpi_yoy']['value'])}%")
    if "fed_funds" in latest and "ust_10y" in latest:
        funds = latest["fed_funds"]["value"]
        t10 = latest["ust_10y"]["value"]
        if funds is not None and t10 is not None:
            t3 = (latest.get("ust_3m") or {}).get("value")
            curve = (t10 - t3) if (t3 is not None and t10 is not None) else None
            curve_str = f", 10Y-3M curve: {curve:+.2f}%" if curve is not None else ""
            lines.append(f"- Fed funds: {_r(funds, 2)}%, UST 10Y: {_r(t10, 2)}%{curve_str}")
    if "unemployment" in latest:
        lines.append(f"- Unemployment: {_r(latest['unemployment']['value'])}%")
    if "recession_prob_12m" in latest:
        rp = latest["recession_prob_12m"]["value"]
        flag = " ⚠️ ELEVATED" if rp is not None and rp >= 0.5 else ""
        lines.append(f"- 12-mo recession probability (NY Fed YC): {rp:.2f}{flag}")
    if "composite_leading_idx" in latest:
        cli = latest["composite_leading_idx"]["value"]
        lines.append(f"- Composite leading index (USSLIND-substitute): {cli}")
    return "\n".join(lines)


def _industry_section(industry: str, conn) -> str:
    try:
        row = conn.execute(text("""
            SELECT cycle_position, demand_growth_12m, demand_growth_3y,
                   supply_growth_3y, regulatory_pressure, catalysts_json,
                   risks_json, confidence_score, as_of_date,
                   supply_response, demand_supply_balance, pricing_power,
                   margin_direction, variant_vs_consensus_json,
                   demand_composition_json, margin_composition_json
            FROM industry_outlook
            WHERE industry = :ind
            ORDER BY as_of_date DESC
            LIMIT 1
        """), {"ind": industry}).fetchone()
    except Exception:
        return ""
    if not row:
        return ""

    import json as _json
    try:
        catalysts = _json.loads(row[5]) if isinstance(row[5], str) else (row[5] or [])
    except Exception:
        catalysts = []
    try:
        risks = _json.loads(row[6]) if isinstance(row[6], str) else (row[6] or [])
    except Exception:
        risks = []

    lines = [
        f"### INDUSTRY VIEW — {industry}",
        f"- Cycle: {row[0]}; reg pressure: {row[4]}; confidence: {row[7]:.2f}",
    ]
    if row[1] is not None or row[2] is not None:
        dg12 = f"{row[1]:.1%}" if row[1] is not None else "n/a"
        dg3y = f"{row[2]:.1%}" if row[2] is not None else "n/a"
        sg3y = f"{row[3]:.1%}" if row[3] is not None else "n/a"
        lines.append(f"- Demand growth: 12mo {dg12}, 3y {dg3y}; supply 3y {sg3y}")

    # Phase 6: demand composition — the headline number decomposed into named
    # end-markets (index 14). Renders "Demand mix: AI/HBM (~65%, +30%, supply-short) · …".
    try:
        dcomp = _json.loads(row[14]) if isinstance(row[14], str) else (row[14] or {})
    except Exception:
        dcomp = {}
    if isinstance(dcomp, dict) and isinstance(dcomp.get("components"), list) and dcomp["components"]:
        comp_parts = []
        for comp in dcomp["components"][:4]:
            if not isinstance(comp, dict) or not comp.get("name"):
                continue
            seg = str(comp["name"])
            bits = []
            if comp.get("share_pct") is not None:
                try:
                    sv = float(comp["share_pct"])
                    if math.isfinite(sv):
                        bits.append(f"~{sv:.0f}%")
                except (TypeError, ValueError):
                    pass
            if comp.get("growth") is not None:
                try:
                    gv = float(comp["growth"])
                    if math.isfinite(gv):
                        bits.append(f"{gv:+.0%}")
                except (TypeError, ValueError):
                    pass
            if comp.get("trend"):
                bits.append(str(comp["trend"]))
            if bits:
                seg += " (" + ", ".join(bits) + ")"
            comp_parts.append(seg)
        if comp_parts:
            mix_line = "- Demand mix: " + " · ".join(comp_parts)
            sf = dcomp.get("swing_factor")
            if sf:
                mix_line += f" — swing: {sf}"
            lines.append(mix_line)

    # Phase 2: forward demand/supply balance + the variant-vs-consensus claim
    # (indices 9-13 — supply_response, demand_supply_balance, pricing_power,
    # margin_direction, variant_vs_consensus_json).
    sr, dsb, pp, md = row[9], row[10], row[11], row[12]
    if dsb is not None or pp or sr or md:
        parts = []
        if dsb is not None:
            parts.append(f"balance {dsb:+.2f}")
        if sr:
            parts.append(f"supply {sr}")
        if pp:
            parts.append(f"pricing power {pp}")
        if md:
            parts.append(f"margins {md}")
        if parts:
            lines.append("- Demand/supply: " + "; ".join(parts))
    try:
        vc = _json.loads(row[13]) if isinstance(row[13], str) else (row[13] or {})
    except Exception:
        vc = {}
    if isinstance(vc, dict) and vc.get("has_variant") and vc.get("claim"):
        ev = vc.get("evidence")
        lines.append(
            f"- VARIANT vs consensus: {vc.get('claim')}"
            + (f" [{ev}]" if ev else "")
        )

    # Phase 7: margin bridge (index 15) — "Margin bridge: ASP +250bps · metals -80bps · …"
    try:
        mcomp = _json.loads(row[15]) if isinstance(row[15], str) else (row[15] or {})
    except Exception:
        mcomp = {}
    if isinstance(mcomp, dict) and isinstance(mcomp.get("bridge"), list) and mcomp["bridge"]:
        legs = []
        for leg in mcomp["bridge"][:4]:
            if not isinstance(leg, dict) or not leg.get("driver"):
                continue
            seg = str(leg["driver"])
            bps = leg.get("contribution_bps")
            if bps is not None:
                try:
                    bv = float(bps)
                    if math.isfinite(bv):
                        seg += f" {int(round(bv)):+d}bps"
                except (TypeError, ValueError, OverflowError):
                    pass
            legs.append(seg)
        if legs:
            mline = "- Margin bridge: " + " · ".join(legs)
            ppb = mcomp.get("pricing_power_basis")
            if ppb:
                mline += f" — pricing basis: {ppb}"
            lines.append(mline)

    if catalysts:
        cat_lines = []
        for c in catalysts[:3]:
            if isinstance(c, dict):
                sign_token = "+" if c.get("sign") == "positive" else "−"
                cat_lines.append(f"  {sign_token} {c.get('name')} ({c.get('horizon_months')}mo)")
        if cat_lines:
            lines.append("- Catalysts:")
            lines.extend(cat_lines)

    if risks:
        risk_lines = []
        for r in risks[:3]:
            if isinstance(r, dict):
                risk_lines.append(f"  · {r.get('name')} ({r.get('severity')})")
        if risk_lines:
            lines.append("- Risks:")
            lines.extend(risk_lines)

    return "\n".join(lines)


def _sector_section(sector: str, conn) -> str:
    try:
        row = conn.execute(text("""
            SELECT composite_score, recommendation, market_implied_view,
                   priced_in_summary, confidence, as_of_date
            FROM sector_strategy
            WHERE sector = :s
            ORDER BY as_of_date DESC
            LIMIT 1
        """), {"s": sector}).fetchone()
    except Exception:
        return ""
    if not row:
        return ""

    lines = [f"### SECTOR STRATEGY — {sector}"]
    rec = row[1] or "neutral"
    score = row[0]
    score_str = f" (composite {score:+.2f})" if score is not None else ""
    lines.append(f"- Recommendation: **{rec.upper()}**{score_str}")
    if row[2]:
        lines.append(f"- Market-implied view: {row[2]}")
    if row[3]:
        lines.append(f"- Variant insight: {row[3]}")
    return "\n".join(lines)


def _themes_section(industry: str, conn) -> str:
    """Top themes touching this industry, ranked hop-asc + magnitude-desc."""
    try:
        from .theme_cascade_graph import themes_touching_industry
        themes = themes_touching_industry(
            industry, conn=conn, max_hop=2, min_magnitude=0.3, limit=4,
        )
    except Exception:
        return ""
    if not themes:
        return ""

    lines = ["### ACTIVE THEMES (cross-sector cascade)"]
    for t in themes[:4]:
        # One line per theme with minimal token cost.
        sign = (
            "+" if t.get("direction") == "positive"
            else ("−" if t.get("direction") == "negative" else "≈")
        )
        mag = t.get("magnitude")
        mag_str = f", mag {mag:.2f}" if mag is not None else ""
        hop_str = f"hop={t.get('hop_distance')}"
        horizon = t.get("time_horizon_months")
        horizon_str = f", {horizon}mo" if horizon else ""
        maturity = t.get("maturity") or "?"
        lines.append(
            f"- [{sign}] {t.get('theme_name')} ({maturity}{horizon_str}, {hop_str}{mag_str})"
        )
        rationale = t.get("rationale") or ""
        if rationale:
            # Cap rationale for token discipline.
            if len(rationale) > 220:
                rationale = rationale[:217] + "…"
            lines.append(f"  · {rationale}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Phase D — news_monitor "recent material events" subsection
# ---------------------------------------------------------------------------

def _render_recent_events_section(
    symbol: str,
    region: str = "us",
    conn=None,
) -> str:
    """Return a markdown subsection listing recent material news events
    touching `symbol`. Empty string when the feature is disabled, no rows
    qualify, or any error occurs.

    Pulls from `news_events` JOIN `news_event_symbol_link` JOIN
    `news_articles_raw` over a configurable lookback window
    (NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS, default 72h). Excludes LOW
    severity. Truncates to NEWS_MONITOR_BRIEFING_MAX_EVENTS rows
    ordered by severity (severe→high→medium) then classified_at desc.
    """
    if not NEWS_MONITOR_BRIEFING_ENABLED or not symbol:
        return ""

    if conn is None:
        try:
            from ..db import get_engine
            eng = get_engine()
            with eng.connect() as c:
                return _render_recent_events_with_conn(symbol, region, c)
        except Exception as e:  # noqa: BLE001
            log.warning("_render_recent_events_section open conn failed for %s: %s", symbol, e)
            return ""
    return _render_recent_events_with_conn(symbol, region, conn)


def _render_recent_events_with_conn(symbol: str, region: str, conn) -> str:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    lookback_hours = max(int(NEWS_MONITOR_BRIEFING_LOOKBACK_HOURS), 1)
    max_events = max(int(NEWS_MONITOR_BRIEFING_MAX_EVENTS), 1)

    if is_sqlite:
        cutoff_clause = "datetime('now', :lookback)"
        params = {
            "sym": symbol.upper(),
            "lookback": f"-{lookback_hours} hours",
            "limit": max_events,
        }
    else:
        cutoff_clause = "now() - (:lookback || ' hours')::interval"
        params = {
            "sym": symbol.upper(),
            "lookback": str(lookback_hours),
            "limit": max_events,
        }

    sql = f"""
        SELECT ne.severity,
               ne.event_type,
               ne.classified_at,
               ne.rationale,
               nar.headline,
               nar.source
        FROM news_events ne
        JOIN news_event_symbol_link link
          ON link.article_id = ne.article_id
        JOIN news_articles_raw nar
          ON nar.id = ne.article_id
        WHERE link.symbol = :sym
          AND LOWER(COALESCE(ne.severity, '')) IN ('severe', 'high', 'medium')
          AND ne.classified_at >= {cutoff_clause}
        ORDER BY
          CASE LOWER(COALESCE(ne.severity, ''))
            WHEN 'severe' THEN 0
            WHEN 'high' THEN 1
            ELSE 2
          END,
          ne.classified_at DESC
        LIMIT :limit
    """

    try:
        rows = conn.execute(text(sql), params).fetchall()
    except Exception as e:  # noqa: BLE001
        log.warning("_render_recent_events query failed for %s: %s", symbol, e)
        return ""
    if not rows:
        return ""

    from .news_sources._textutil import strip_html
    now = datetime.now(tz=timezone.utc)
    lines = [
        f"### RECENT MATERIAL EVENTS (last {lookback_hours}h)"
    ]
    for r in rows:
        severity = (r[0] or "").upper() or "UNKNOWN"
        event_type = r[1] or "event"
        classified_at = r[2]
        rationale = r[3] or ""
        headline = strip_html(r[4])
        source = r[5] or "unknown"

        age_str = _format_age(classified_at, now)

        body = rationale.strip() or headline.strip() or "(no summary)"
        # Token discipline — cap one-line summaries.
        if len(body) > 220:
            body = body[:217] + "…"
        # Strip newlines from the body to keep one bullet per row.
        body = " ".join(body.split())

        lines.append(
            f"- [{severity} • {event_type} • {age_str}] {body} ({source})"
        )

    return "\n".join(lines)


def _format_age(classified_at: Any, now: datetime) -> str:
    """Format the age between `classified_at` and `now` as 'Xh ago' or
    'Xd ago'. Returns 'recent' if parsing fails."""
    if classified_at is None:
        return "recent"
    try:
        if isinstance(classified_at, str):
            ts = classified_at.strip()
            # Normalize trailing Z → +00:00 for fromisoformat.
            if ts.endswith("Z"):
                ts = ts[:-1] + "+00:00"
            dt = datetime.fromisoformat(ts)
        elif isinstance(classified_at, datetime):
            dt = classified_at
        else:
            return "recent"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = now - dt
        total_seconds = delta.total_seconds()
        if total_seconds < 0:
            return "just now"
        hours = total_seconds / 3600.0
        if hours < 1:
            return "<1h ago"
        if hours < 48:
            return f"{int(round(hours))}h ago"
        days = hours / 24.0
        return f"{int(round(days))}d ago"
    except Exception:  # noqa: BLE001
        return "recent"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today_iso() -> str:
    return datetime.now(tz=timezone.utc).date().isoformat()
