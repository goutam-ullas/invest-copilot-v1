from __future__ import annotations

"""
Peer cross-read (Phase 3 — mosaic independence).

Triangulates a company's OWN growth/demand narrative against what its peers
are independently reporting. Mosaic principle: if a company guides up while
its whole peer cohort guides down, that's an independent signal to scrutinise
the company's story — either it's genuinely outperforming, or over-promising.

Uses only data we already ingest (peer group, historical revenue CAGR, filing
guidance direction) — no new vendor, free. Tagged INDEPENDENT: the evidence is
peers' disclosures, not the subject's.

All entry points return dict | None and never raise.
"""

import logging
import os
import statistics
from typing import Any

from ..db import get_engine

log = logging.getLogger(__name__)

PEER_CROSSREAD_ENABLED = os.getenv("PEER_CROSSREAD_ENABLED", "1").lower() in ("1", "true", "yes")
_MAX_PEERS = int(os.getenv("PEER_CROSSREAD_MAX_PEERS", "6"))
_MIN_PEERS = int(os.getenv("PEER_CROSSREAD_MIN_PEERS", "3"))
# Growth is "ahead"/"behind" the cohort when it differs from the peer median
# by more than this (absolute CAGR difference).
_GROWTH_BAND = float(os.getenv("PEER_CROSSREAD_GROWTH_BAND", "0.03"))


def fetch_peer_crossread(symbol: str, conn: Any = None, max_peers: int | None = None) -> dict | None:
    """Cross-read the subject against its peer cohort. Returns None when the
    feature is off or fewer than _MIN_PEERS peers have usable data."""
    if not PEER_CROSSREAD_ENABLED:
        return None
    symbol = (symbol or "").strip().upper()
    if not symbol:
        return None
    max_peers = max_peers or _MAX_PEERS

    owns = False
    try:
        if conn is None:
            conn = get_engine().connect()
            owns = True

        from .comps_engine import build_peer_group
        peers = build_peer_group(symbol, conn, max_peers=max_peers) or []
        peers = [p for p in peers if p and p.upper() != symbol][:max_peers]
        if len(peers) < _MIN_PEERS:
            return None

        subj = _symbol_profile(symbol, conn)
        peer_profiles = [pp for p in peers if (pp := _symbol_profile(p, conn))]
        # Require enough peers with at least one usable field.
        usable = [p for p in peer_profiles if p.get("growth_5y") is not None or p.get("guidance")]
        if len(usable) < _MIN_PEERS:
            return None

        # ── Growth trajectory vs cohort ──────────────────────────────
        peer_growths = [p["growth_5y"] for p in peer_profiles if p.get("growth_5y") is not None]
        peer_median_growth = round(statistics.median(peer_growths), 4) if peer_growths else None
        subj_growth = subj.get("growth_5y") if subj else None
        growth_vs_peers = None
        if subj_growth is not None and peer_median_growth is not None:
            diff = subj_growth - peer_median_growth
            growth_vs_peers = (
                "ahead" if diff > _GROWTH_BAND
                else "behind" if diff < -_GROWTH_BAND
                else "inline"
            )

        # ── Guidance direction vs cohort ─────────────────────────────
        mix = {"raised": 0, "lowered": 0, "maintained": 0, "not_given": 0}
        for p in peer_profiles:
            g = (p.get("guidance") or "not_given").lower()
            if g not in mix:
                g = "not_given"
            mix[g] += 1
        subj_guidance = (subj.get("guidance") if subj else None) or None

        # Net peer guidance direction (raised - lowered).
        peer_net = mix["raised"] - mix["lowered"]
        peer_dir = "raising" if peer_net > 0 else "lowering" if peer_net < 0 else "mixed"

        guidance_divergence = False
        if subj_guidance == "raised" and peer_net < 0:
            guidance_divergence = True   # subject up while cohort down
        elif subj_guidance == "lowered" and peer_net > 0:
            guidance_divergence = True   # subject down while cohort up

        interp = _interpret(symbol, growth_vs_peers, subj_guidance, peer_dir, guidance_divergence)

        return {
            "symbol": symbol,
            "peer_count": len(peer_profiles),
            "peers": [p["symbol"] for p in peer_profiles],
            "subject_growth_5y": round(subj_growth, 4) if subj_growth is not None else None,
            "peer_median_growth_5y": peer_median_growth,
            "growth_vs_peers": growth_vs_peers,
            "subject_guidance": subj_guidance,
            "peer_guidance_mix": mix,
            "peer_guidance_direction": peer_dir,
            "guidance_divergence": guidance_divergence,
            "interpretation": interp,
        }
    except Exception as e:
        log.warning("fetch_peer_crossread(%s) failed: %s", symbol, e)
        return None
    finally:
        if owns and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _symbol_profile(sym: str, conn: Any) -> dict | None:
    """Pull the independent-comparison fields for one symbol: historical 5y
    revenue CAGR + latest filing guidance direction."""
    sym = (sym or "").strip().upper()
    if not sym:
        return None
    growth_5y = None
    try:
        from .forward_model import _extract_historical
        hist = _extract_historical(sym, conn) or {}
        g = hist.get("rev_cagr_5y")
        if g is not None:
            growth_5y = float(g)
    except Exception:
        pass
    guidance = None
    try:
        from .filing_sentiment import fetch_filing_sentiment
        fs = fetch_filing_sentiment(sym) or {}
        guidance = fs.get("guidance_direction")
    except Exception:
        pass
    if growth_5y is None and not guidance:
        return None
    return {"symbol": sym, "growth_5y": growth_5y, "guidance": guidance}


def _interpret(symbol, growth_vs_peers, subj_guidance, peer_dir, divergence) -> str:
    parts: list[str] = []
    if growth_vs_peers:
        parts.append(f"{symbol} historical growth is {growth_vs_peers} its peer cohort")
    if subj_guidance and subj_guidance != "not_given":
        parts.append(f"company guidance {subj_guidance}; peer cohort {peer_dir}")
    if divergence:
        parts.append(
            "DIVERGENCE — the company's guidance direction runs opposite its "
            "peers; scrutinise whether it is genuinely outperforming or "
            "over-promising (independent peer evidence)"
        )
    return ". ".join(parts) if parts else "Insufficient peer signal."
