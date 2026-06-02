"""Render a `## MACRO CONTEXT` block for the LA initial prompt.

Reads the latest panel + regime + sector and emits a short text
block. Returns empty string when no macro data is available so the
prompt assembly stays graceful.

Block format (example):
  ## MACRO CONTEXT (as of 2026-05-18)
  Regime: late_cycle · Recession prob: 38% · 10Y Treasury: 4.45% (rising 90d)
  Active signals: curve_inverted, lei_negative, hy_widening
  Geopolitics: stress 62/100 — themes: US-China tariffs, Middle East tension
  Implication for Technology: <one-line LA-readable guidance>
  Recent macro events: [SEVERE] Trump 25% tariff on EU autos — 2d ago …
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

log = logging.getLogger(__name__)


# Anti-overreaction guardrail #4: time-decay weighting. Events whose
# horizon_impact_days field has elapsed get suppressed from the LA
# context block. The LA never sees stale severity spikes; the math
# only acts on signals within their declared impact window.
_DECAY_FLOOR = 0.20  # events past 80% of their horizon are dropped.


def _event_decay_multiplier(age_days: float, horizon_days: int | None) -> float:
    """Linear decay over the event's declared horizon.

    age_days=0 → 1.0; age_days=horizon → 0.0; clamped to [0,1].
    Falls back to a 14-day default horizon when the classifier didn't
    supply one (matches the cadence at which `severity` becomes stale).
    """
    h = float(horizon_days) if horizon_days and horizon_days > 0 else 14.0
    return max(0.0, min(1.0, 1.0 - (max(0.0, age_days) / h)))


def _fmt_pct(v: Any, places: int = 1) -> str:
    if v is None:
        return "n/a"
    try:
        return f"{float(v):.{places}f}%"
    except Exception:
        return "n/a"


def _fmt_bps(v: Any) -> str:
    if v is None:
        return "n/a"
    try:
        return f"{float(v) * 100:.0f} bps"
    except Exception:
        return "n/a"


def build_macro_context_block(symbol: str, sector: str | None, conn=None) -> str:
    """Render the macro context block. Returns empty string when no
    macro data is available."""
    try:
        from .macro_panel import get_latest_panel, get_trend
        from .macro_regime import get_latest_regime, get_implication
    except Exception:
        return ""

    try:
        panel = get_latest_panel(conn)
        if not panel:
            return ""
        regime_row = get_latest_regime(conn)
    except Exception as e:
        log.debug("macro_context_block read failed: %s", e)
        return ""

    if not panel:
        return ""

    # Pull a few headline numbers + 90d trends for the four most-cited
    # indicators.
    lines: list[str] = []
    today_iso = date.today().isoformat()
    regime_label = (regime_row or {}).get("regime") or "expansion"
    recession_prob = (regime_row or {}).get("recession_prob")
    active_signals = (regime_row or {}).get("active_signals") or []

    # Header line.
    dgs10 = panel.get("dgs10")
    rate_dir = ""
    try:
        rt = get_trend("dgs10", lookback_days=90, conn=conn)
        if rt:
            rate_dir = f" ({rt.get('direction')} 90d)"
    except Exception:
        pass
    header_bits = [f"Regime: {regime_label}"]
    if recession_prob is not None:
        header_bits.append(f"Recession prob: {_fmt_pct(recession_prob, 0)}")
    if dgs10 is not None:
        header_bits.append(f"10Y Treasury: {_fmt_pct(dgs10, 2)}{rate_dir}")
    lines.append(" · ".join(header_bits))

    # Active signals line.
    if active_signals:
        lines.append(f"Active signals: {', '.join(active_signals)}")

    # Key indicator block — pick a few that almost every reader cares about.
    indicator_bits: list[str] = []
    t10y2y = panel.get("t10y2y")
    if t10y2y is not None:
        tag = " (inverted)" if float(t10y2y) < 0 else ""
        indicator_bits.append(f"Curve 2s10s: {_fmt_bps(t10y2y)}{tag}")
    hy_oas = panel.get("bamlh0a0hym2")
    if hy_oas is not None:
        indicator_bits.append(f"HY OAS: {_fmt_pct(hy_oas, 0)}")
    cpi_yoy = panel.get("cpi_yoy")
    if cpi_yoy is not None:
        indicator_bits.append(f"CPI YoY: {_fmt_pct(cpi_yoy, 1)}")
    vix = panel.get("vixcls")
    if vix is not None:
        indicator_bits.append(f"VIX: {float(vix):.0f}")
    if indicator_bits:
        lines.append("Cross-asset: " + " · ".join(indicator_bits))

    # Geopolitics line.
    try:
        from .geopolitics_engine import get_latest_geopolitics
        geo = get_latest_geopolitics(conn)
        if geo:
            stress = geo.get("stress_score")
            themes = geo.get("active_themes") or []
            theme_text = ""
            if themes:
                # Themes are list[dict{theme, severity, regions}]; render short.
                names = []
                for t in themes[:3]:
                    if isinstance(t, dict):
                        names.append(t.get("theme") or t.get("name") or "")
                    elif isinstance(t, str):
                        names.append(t)
                names = [n for n in names if n]
                if names:
                    theme_text = f" — themes: {', '.join(names)}"
            if stress is not None:
                lines.append(f"Geopolitics: stress {int(stress)}/100{theme_text}")
            elif theme_text:
                lines.append(f"Geopolitics:{theme_text}")
    except Exception:
        pass

    # Sector-specific implication.
    try:
        implication = get_implication(regime_label, sector)
        if implication:
            lines.append(f"Implication for {sector or 'this sector'}: {implication}")
    except Exception:
        pass

    # Recent macro-level events (policy / geopolitical / regulatory).
    # Time-decayed so the LA only sees signals still within their
    # declared impact window — this is anti-overreaction guardrail #4.
    try:
        events_block = _render_macro_events_block(conn=conn, lookback_days=7, max_events=5)
        if events_block:
            lines.append(events_block)
    except Exception as e:
        log.debug("macro_context_block events read failed: %s", e)

    # Central-bank policy stance (Phase 4) — recency-weighted average
    # hawkish/dovish score per region from BIS-classified speeches.
    try:
        stance_line = _render_policy_stance_line(lookback_days=30)
        if stance_line:
            lines.append(stance_line)
    except Exception as e:
        log.debug("macro_context_block policy_stance read failed: %s", e)

    if not lines:
        return ""

    header = f"### MACRO CONTEXT (as of {today_iso})"
    return header + "\n" + "\n".join(lines)


def _render_macro_events_block(
    conn=None,
    lookback_days: int = 7,
    max_events: int = 5,
) -> str:
    """Return a one-line summary of recent material macro events.

    Filters: severity in (high, severe); event_type in
    (macro_pivot, geopolitical, regulatory_action). Time-decay
    suppresses events past 80% of their declared horizon.
    Empty string when nothing qualifies.
    """
    try:
        from sqlalchemy import text
        from app.db import get_engine
    except Exception:
        return ""

    eng_local = None
    own_conn = False
    if conn is None:
        try:
            eng_local = get_engine()
            conn = eng_local.connect()
            own_conn = True
        except Exception:
            return ""

    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
    try:
        rows = conn.execute(
            text("""
                SELECT e.event_type, e.severity, e.rationale,
                       e.horizon_impact_days, e.classified_at,
                       a.headline
                  FROM news_events e
                  JOIN news_articles_raw a ON a.id = e.article_id
                 WHERE e.is_material = 1
                   AND e.severity IN ('high','severe')
                   AND e.event_type IN ('macro_pivot','geopolitical','regulatory_action')
                   AND e.classified_at >= :since
                 ORDER BY
                   CASE e.severity WHEN 'severe' THEN 2 ELSE 1 END DESC,
                   e.classified_at DESC
                 LIMIT :lim
            """),
            {"since": since, "lim": max_events * 3},  # over-pull, then decay-filter
        ).fetchall()
    except Exception:
        if own_conn and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        return ""
    if own_conn and conn is not None:
        try:
            conn.close()
        except Exception:
            pass

    from .news_sources._textutil import strip_html
    now = datetime.now(timezone.utc)
    surviving: list[str] = []
    for r in rows:
        d = dict(r._mapping) if hasattr(r, "_mapping") else dict(r)
        ts_raw = d.get("classified_at")
        try:
            ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except Exception:
            continue
        age_days = (now - ts).total_seconds() / 86400.0
        decay = _event_decay_multiplier(age_days, d.get("horizon_impact_days"))
        if decay <= _DECAY_FLOOR:
            continue
        # Compact tag line: [SEVERE] headline — Nd ago
        sev = (d.get("severity") or "").upper()
        head = strip_html(d.get("headline"))
        if len(head) > 110:
            head = head[:107] + "…"
        days_ago = max(0, int(round(age_days)))
        ago = "today" if days_ago == 0 else f"{days_ago}d ago"
        surviving.append(f"  • [{sev}] {head} — {ago}")
        if len(surviving) >= max_events:
            break

    if not surviving:
        return ""
    return "Recent macro events (time-decayed):\n" + "\n".join(surviving)


def _render_policy_stance_line(lookback_days: int = 30) -> str:
    """Recency-weighted average hawkish/dovish score per region.

    Returns "Policy stance: Fed +0.32 (hawkish, 3 speeches); ECB -0.15
    (dovish, 4 speeches); BoE 0.00 (neutral, 1 speech)" or empty string.
    """
    try:
        from .policy_extraction import get_policy_stance
        rows = get_policy_stance(region=None, lookback_days=lookback_days, limit=40)
    except Exception:
        return ""
    if not rows:
        return ""

    from collections import defaultdict
    agg: dict[str, dict[str, float]] = defaultdict(lambda: {"sum": 0.0, "w": 0.0, "n": 0})
    now = datetime.now(timezone.utc)
    for r in rows:
        try:
            reg = (r.get("region") or "").upper()
            if reg not in ("US", "EU", "GB", "JP", "CN"):
                continue
            score = r.get("hawkish_dovish_score")
            if score is None:
                continue
            ts_str = r.get("statement_date") or r.get("classified_at")
            ts = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_days = max(1.0, (now - ts).total_seconds() / 86400.0)
            w = 1.0 / age_days
            agg[reg]["sum"] += float(score) * w
            agg[reg]["w"] += w
            agg[reg]["n"] += 1
        except Exception:
            continue

    region_labels = {"US": "Fed", "EU": "ECB", "GB": "BoE", "JP": "BoJ", "CN": "PBoC"}
    bits: list[str] = []
    for reg in ("US", "EU", "GB", "JP", "CN"):
        a = agg.get(reg)
        if not a or a["w"] <= 0 or a["n"] == 0:
            continue
        score = a["sum"] / a["w"]
        tag = "neutral"
        if score >= 0.25:
            tag = "hawkish"
        elif score <= -0.25:
            tag = "dovish"
        bits.append(f"{region_labels[reg]} {score:+.2f} ({tag}, {a['n']} speech{'es' if a['n'] != 1 else ''})")

    if not bits:
        return ""
    return "Policy stance: " + "; ".join(bits)
