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
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

log = logging.getLogger(__name__)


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

    if not lines:
        return ""

    header = f"## MACRO CONTEXT (as of {today_iso})"
    return header + "\n" + "\n".join(lines)
