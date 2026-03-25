"""Batch quantitative valuation for the full stock universe.

Scores ~2,500 stocks using pure math — no LLM calls.
Produces POSITIVE/NEUTRAL/NEGATIVE views with upside targets
that the strategy layer uses to source opportunities.

Cost: $0 (pure compute, ~20s for 2,500 symbols).
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

UNIVERSE_SCORER_ENABLED = os.getenv("UNIVERSE_SCORER_ENABLED", "1").lower() in ("1", "true", "yes")

# Composite weights (no LLM quality — use quant quality instead)
W_VALUATION = 0.45
W_QUALITY = 0.30
W_RISK = 0.25


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
        return f if f == f else None  # NaN check
    except (ValueError, TypeError):
        return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _median(vals: list[float]) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    if n % 2 == 1:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) / 2


def _winsorize(vals: list[float], pct: float = 0.05) -> list[float]:
    if len(vals) < 5:
        return vals
    s = sorted(vals)
    lo_idx = max(1, int(len(s) * pct))
    hi_idx = min(len(s) - 2, int(len(s) * (1 - pct)))
    lo, hi = s[lo_idx], s[hi_idx]
    return [_clamp(v, lo, hi) for v in vals]


def run_universe_scoring(region: str = "us") -> dict:
    """Score the full screener universe quantitatively.

    Returns {"ok": bool, "scored": int, "positive": int, "neutral": int, "negative": int}.
    """
    if not UNIVERSE_SCORER_ENABLED:
        return {"ok": True, "skipped": True, "reason": "disabled"}

    try:
        eng = get_engine()
        run_ts = datetime.now(timezone.utc)

        # ── Step 1: Load universe from latest screener run ───────────────
        with eng.connect() as conn:
            latest_run = conn.execute(text(
                "SELECT MAX(run_ts) FROM screen_results"
            )).fetchone()[0]
            if not latest_run:
                return {"ok": False, "error": "no screener data"}

            rows = conn.execute(text("""
                SELECT symbol, sector, industry, market_cap, price,
                       pe_fwd, ps_fwd, ev_ebitda, vol_1y, beta,
                       score_value, score_quality, score_growth,
                       score_momentum, score_risk
                FROM screen_results
                WHERE run_ts = :rts AND market_cap > 500000000
                ORDER BY market_cap DESC
            """), {"rts": latest_run}).fetchall()

        universe = [dict(r._mapping) for r in rows]
        log.info("universe_scorer: loaded %d symbols from screener", len(universe))

        if not universe:
            return {"ok": False, "error": "empty universe"}

        # ── Step 2: Enrich with FMP consensus ────────────────────────────
        _enrich_from_consensus(universe, eng)

        # ── Step 3: Compute industry-level medians ───────────────────────
        medians = _compute_medians(universe)

        # ── Step 4: Score each symbol ────────────────────────────────────
        scores = []
        for row in universe:
            score = _score_symbol(row, medians)
            if score:
                scores.append(score)

        # ── Step 5: Persist ──────────────────────────────────────────────
        _persist_scores(scores, run_ts, region, eng)

        views = {}
        for s in scores:
            views[s["view"]] = views.get(s["view"], 0) + 1

        log.info(
            "universe_scorer: scored %d symbols — %s",
            len(scores), views,
        )
        return {
            "ok": True,
            "scored": len(scores),
            "positive": views.get("POSITIVE", 0),
            "neutral": views.get("NEUTRAL", 0),
            "negative": views.get("NEGATIVE", 0),
            "run_ts": run_ts.isoformat(),
        }

    except Exception as e:
        log.exception("universe_scorer failed: %s", e)
        return {"ok": False, "error": str(e)}


def _enrich_from_consensus(universe: list[dict], eng: Any) -> None:
    """Batch-enrich universe with forward PE from consensus_estimates."""
    try:
        with eng.connect() as conn:
            # NTM EPS (nearest forward period)
            rows = conn.execute(text("""
                SELECT DISTINCT ON (symbol)
                    symbol, eps_est_mean, rev_est_mean
                FROM consensus_estimates
                WHERE eps_est_mean IS NOT NULL AND eps_est_mean > 0
                ORDER BY symbol, period_end ASC
            """)).fetchall()
            est_map = {r[0]: {"eps": r[1], "rev": r[2]} for r in rows}

            # Full trajectory for growth rate
            traj_rows = conn.execute(text("""
                SELECT symbol, period_end, eps_est_mean
                FROM consensus_estimates
                WHERE eps_est_mean IS NOT NULL AND eps_est_mean > 0
                ORDER BY symbol, period_end ASC
            """)).fetchall()
            traj_map: dict[str, list[tuple[str, float]]] = {}
            for r in traj_rows:
                traj_map.setdefault(r[0], []).append((str(r[1]), r[2]))

        enriched = 0
        for row in universe:
            sym = row.get("symbol", "")
            est = est_map.get(sym)
            if not est:
                continue
            price = _safe_float(row.get("price"))
            mktcap = _safe_float(row.get("market_cap"))
            eps = _safe_float(est.get("eps"))
            rev = _safe_float(est.get("rev"))

            if eps and eps > 0 and price and price > 0 and not _safe_float(row.get("pe_fwd")):
                row["pe_fwd"] = price / eps
                enriched += 1
            if rev and rev > 0 and mktcap and mktcap > 0 and not _safe_float(row.get("ps_fwd")):
                row["ps_fwd"] = mktcap / rev

            # Growth rate
            traj = traj_map.get(sym)
            if traj and len(traj) >= 2 and traj[0][1] > 0:
                row["fwd_eps_growth"] = (traj[1][1] / traj[0][1]) - 1.0
            # EPS trajectory for DCF
            if traj and len(traj) >= 2:
                row["consensus_eps_trajectory"] = traj

        if enriched:
            log.info("universe_scorer: enriched %d symbols with consensus", enriched)
    except Exception as e:
        log.warning("universe_scorer: consensus enrichment failed: %s", e)


def _compute_medians(universe: list[dict]) -> dict[str, dict[str, float | None]]:
    """Industry-level median multiples with sector fallback."""
    MIN_PEERS = 3
    industry_groups: dict[str, list[dict]] = {}
    sector_groups: dict[str, list[dict]] = {}
    for r in universe:
        industry = (r.get("industry") or "").strip()
        sector = (r.get("sector") or "Unknown").strip() or "Unknown"
        if industry:
            industry_groups.setdefault(industry, []).append(r)
        sector_groups.setdefault(sector, []).append(r)

    medians: dict[str, dict[str, float | None]] = {}
    for sector, rows in sector_groups.items():
        medians[sector] = _group_medians(rows)
    for industry, rows in industry_groups.items():
        m = _group_medians(rows)
        if (m.get("peer_count") or 0) >= MIN_PEERS:
            medians[industry] = m

    return medians


def _group_medians(rows: list[dict]) -> dict[str, float | None]:
    pe_vals = [v for v in (_safe_float(r.get("pe_fwd")) for r in rows) if v and v > 0]
    ps_vals = [v for v in (_safe_float(r.get("ps_fwd")) for r in rows) if v and v > 0]
    ev_vals = [v for v in (_safe_float(r.get("ev_ebitda")) for r in rows) if v and v > 0]
    ey_vals = [1.0 / v for v in pe_vals if v > 0]
    return {
        "pe_fwd": _median(_winsorize(pe_vals)),
        "ps_fwd": _median(_winsorize(ps_vals)),
        "ev_ebitda": _median(_winsorize(ev_vals)),
        "earnings_yield": _median(_winsorize(ey_vals)),
        "fcf_yield": None,
        "peer_count": len(pe_vals),
    }


def _score_symbol(row: dict, medians: dict) -> dict | None:
    """Score a single symbol — pure math, no LLM."""
    symbol = row.get("symbol")
    price = _safe_float(row.get("price"))
    if not symbol or not price or price <= 0:
        return None

    industry = (row.get("industry") or "").strip()
    sector = (row.get("sector") or "Unknown").strip()
    med = medians.get(industry) or medians.get(sector, {})

    pe_fwd = _safe_float(row.get("pe_fwd"))
    ps_fwd = _safe_float(row.get("ps_fwd"))
    ev_ebitda = _safe_float(row.get("ev_ebitda"))
    vol_1y = _safe_float(row.get("vol_1y"))
    growth = _safe_float(row.get("fwd_eps_growth"))
    mktcap = _safe_float(row.get("market_cap"))

    # ── Valuation anchors ────────────────────────────────────────────
    anchors: list[tuple[str, float, float]] = []  # (method, target_price, weight)

    med_pe = _safe_float(med.get("pe_fwd"))
    if pe_fwd and pe_fwd > 0 and med_pe and med_pe > 0:
        # Sector PE anchor
        target = price * (med_pe / pe_fwd)
        if target > 0:
            anchors.append(("sector_pe", target, 1.0))

    med_ps = _safe_float(med.get("ps_fwd"))
    if ps_fwd and ps_fwd > 0 and med_ps and med_ps > 0:
        target = price * (med_ps / ps_fwd)
        if target > 0:
            anchors.append(("sector_ps", target, 0.8))

    med_ev = _safe_float(med.get("ev_ebitda"))
    if ev_ebitda and ev_ebitda > 0 and med_ev and med_ev > 0:
        target = price * (med_ev / ev_ebitda)
        if target > 0:
            anchors.append(("sector_ev_ebitda", target, 0.9))

    # PEG anchor
    if pe_fwd and pe_fwd > 0 and growth and growth > 0.02:
        peg = pe_fwd / (growth * 100)
        fair_peg = 1.5
        fair_pe = fair_peg * growth * 100
        target = price * (fair_pe / pe_fwd)
        if target > 0:
            anchors.append(("peg_ratio", target, 1.1))

    # Earnings yield anchor
    med_ey = _safe_float(med.get("earnings_yield"))
    if pe_fwd and pe_fwd > 0 and med_ey and med_ey > 0:
        stock_ey = 1.0 / pe_fwd
        target = price * (stock_ey / med_ey)
        if target > 0:
            anchors.append(("earnings_yield", target, 0.95))

    # Consensus DCF
    traj = row.get("consensus_eps_trajectory")
    if traj and len(traj) >= 3:
        beta_val = _safe_float(row.get("beta")) or 1.0
        wacc = 0.045 + beta_val * 0.05
        dcf_val = 0.0
        for i, (_, eps_i) in enumerate(traj[:5]):
            dcf_val += eps_i / ((1 + wacc) ** (i + 1))
        terminal_pe = med_pe or 15.0
        terminal = (traj[-1][1] * terminal_pe) / ((1 + wacc) ** len(traj[:5]))
        dcf_target = dcf_val + terminal
        if dcf_target > 0:
            anchors.append(("consensus_dcf", dcf_target, 1.3))

    if not anchors:
        return {
            "symbol": symbol, "view": "NEUTRAL", "conviction": 40.0,
            "target_base": None, "upside_pct": None, "confidence": 0.0,
            "score_valuation": 40.0, "score_quality": 50.0, "score_risk": 50.0,
            "score_composite": 43.0,
            "industry": industry, "sector": sector,
            "market_cap": mktcap, "pe_fwd": pe_fwd, "ps_fwd": ps_fwd,
            "ev_ebitda": ev_ebitda, "fcf_yield": None, "growth_rate": growth,
            "vol_1y": vol_1y,
        }

    # Weighted average target
    total_w = sum(w for _, _, w in anchors)
    raw_base = sum(v * w for _, v, w in anchors) / total_w

    # Volatility cap
    max_dev = 0.35
    if vol_1y and vol_1y > 0:
        max_dev = _clamp(1.25 * vol_1y, 0.20, 0.80)
    cap_low = price * (1.0 - max_dev)
    cap_high = price * (1.0 + max_dev)
    base = _clamp(raw_base, cap_low, cap_high)

    # Dispersion check
    anchor_vals = [v for _, v, _ in anchors]
    dispersion = (max(anchor_vals) / min(anchor_vals) - 1.0) if len(anchor_vals) > 1 and min(anchor_vals) > 0 else 0.0
    max_dispersion = 0.9 + max(0, (len(anchors) - 2)) * 0.2

    upside = (base / price) - 1.0
    confidence = 0.45 + min(0.20, 0.05 * len(anchors))
    if dispersion > max_dispersion:
        confidence = _clamp(confidence - 0.15, 0.25, 0.45)

    target_available = dispersion <= max_dispersion or len(anchors) >= 3

    # ── Scores ───────────────────────────────────────────────────────
    # Valuation score
    if target_available and upside is not None:
        val_score = _clamp(50.0 + 180.0 * upside, 0.0, 100.0)
    else:
        val_score = 40.0

    # Quality score (pure formula — no LLM)
    sq = _safe_float(row.get("score_quality")) or 0.0
    # Normalize screener z-score to 0-100
    quality_score = _clamp(50.0 + sq * 20.0, 10.0, 90.0)

    # Risk score
    risk_score = 65.0
    if vol_1y:
        if vol_1y >= 0.70:
            risk_score -= 18.0
        elif vol_1y >= 0.50:
            risk_score -= 12.0
        elif vol_1y >= 0.35:
            risk_score -= 6.0

    # Composite
    composite = (
        W_VALUATION * val_score
        + W_QUALITY * quality_score
        + W_RISK * risk_score
    )

    # View determination
    if not target_available:
        view = "NEUTRAL"
    elif upside is not None and upside <= -0.10:
        view = "NEGATIVE"
    elif upside is not None and upside < 0.0:
        view = "NEUTRAL"
    elif upside is not None and upside >= 0.10 and composite >= 55.0:
        view = "POSITIVE"
    elif upside is not None and composite >= 65.0 and upside >= 0.05:
        view = "POSITIVE"
    elif composite < 45.0:
        view = "NEGATIVE"
    else:
        view = "NEUTRAL"

    conviction = _clamp(composite, 20.0, 90.0)

    return {
        "symbol": symbol,
        "view": view,
        "conviction": round(conviction, 1),
        "target_base": round(base, 2) if target_available else None,
        "upside_pct": round(upside, 4) if target_available else None,
        "confidence": round(confidence, 3),
        "score_valuation": round(val_score, 1),
        "score_quality": round(quality_score, 1),
        "score_risk": round(risk_score, 1),
        "score_composite": round(composite, 1),
        "industry": industry,
        "sector": sector,
        "market_cap": mktcap,
        "pe_fwd": round(pe_fwd, 2) if pe_fwd else None,
        "ps_fwd": round(ps_fwd, 2) if ps_fwd else None,
        "ev_ebitda": round(ev_ebitda, 2) if ev_ebitda else None,
        "fcf_yield": None,
        "growth_rate": round(growth, 4) if growth else None,
        "vol_1y": round(vol_1y, 4) if vol_1y else None,
    }


def _persist_scores(scores: list[dict], run_ts: datetime, region: str, eng: Any) -> None:
    """Batch upsert scores into universe_scores table."""
    if not scores:
        return
    try:
        is_pg = eng.dialect.name != "sqlite"
        with eng.connect() as conn:
            for s in scores:
                if is_pg:
                    conn.execute(text("""
                        INSERT INTO universe_scores (
                            symbol, region, run_ts, target_base, upside_pct, confidence,
                            score_valuation, score_quality, score_risk, score_composite,
                            view, conviction, industry, sector, market_cap,
                            pe_fwd, ps_fwd, ev_ebitda, fcf_yield, growth_rate, vol_1y
                        ) VALUES (
                            :symbol, :region, :run_ts, :target_base, :upside_pct, :confidence,
                            :score_valuation, :score_quality, :score_risk, :score_composite,
                            :view, :conviction, :industry, :sector, :market_cap,
                            :pe_fwd, :ps_fwd, :ev_ebitda, :fcf_yield, :growth_rate, :vol_1y
                        )
                        ON CONFLICT (symbol, region, run_ts) DO UPDATE SET
                            target_base = EXCLUDED.target_base,
                            upside_pct = EXCLUDED.upside_pct,
                            confidence = EXCLUDED.confidence,
                            score_valuation = EXCLUDED.score_valuation,
                            score_quality = EXCLUDED.score_quality,
                            score_risk = EXCLUDED.score_risk,
                            score_composite = EXCLUDED.score_composite,
                            view = EXCLUDED.view,
                            conviction = EXCLUDED.conviction
                    """), {**s, "region": region, "run_ts": run_ts})
                else:
                    conn.execute(text("""
                        INSERT OR REPLACE INTO universe_scores (
                            symbol, region, run_ts, target_base, upside_pct, confidence,
                            score_valuation, score_quality, score_risk, score_composite,
                            view, conviction, industry, sector, market_cap,
                            pe_fwd, ps_fwd, ev_ebitda, fcf_yield, growth_rate, vol_1y
                        ) VALUES (
                            :symbol, :region, :run_ts, :target_base, :upside_pct, :confidence,
                            :score_valuation, :score_quality, :score_risk, :score_composite,
                            :view, :conviction, :industry, :sector, :market_cap,
                            :pe_fwd, :ps_fwd, :ev_ebitda, :fcf_yield, :growth_rate, :vol_1y
                        )
                    """), {**s, "region": region, "run_ts": run_ts})
            conn.commit()
        log.info("universe_scorer: persisted %d scores", len(scores))
    except Exception as e:
        log.exception("universe_scorer: persist failed: %s", e)
