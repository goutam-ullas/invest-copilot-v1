# app/evals/evidence_pack.py
"""A3 — PIT INDEPENDENT-data evidence pack (Cycle 2, Phase A).

WHY: every LLM-analyst test so far (F1, F1') fed the model ONLY company-SELF-REPORTED filing
text. Real desks get their edge from the *mosaic* — the independent read that contradicts or
corroborates what management says. We already hold a rich independent layer, much of it unused:
Layer A macro tilt (built+validated but never read), analyst revisions, insider Form 4, 13F
institutional flow, short interest / dark-pool volume / fails-to-deliver, options flow, and a
139k-article news corpus. This assembles them into ONE PIT dict per (symbol, anchor).

LEAK SAFETY IS THE WHOLE POINT: every sub-query carries an explicit `<= :anchor` bound, and it
is centralized here so no caller can bypass it. Two PIT subtleties are handled deliberately:
  - 13F institutional keys on `filing_date` (when it became public), NOT `period_date`.
  - news keys on the ARTICLE's `published_at`, NOT `news_events.classified_at` (we classified
    those articles later; using classified_at would leak).
Use `audit_pit()` to assert no field post-dates the anchor.

Every source is independent of company self-reporting (prices/analysts/insiders/institutions/
positioning/macro/media). Deterministic + free — no LLM in this module.
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _rollback(conn) -> None:
    """A failed query aborts the Postgres transaction; without this every LATER query in the
    pack silently returns nothing (which masqueraded as 'this symbol has no data')."""
    try:
        conn.rollback()
    except Exception:
        pass


def _one(conn, sql: str, **params) -> dict | None:
    try:
        r = conn.execute(text(sql), params).fetchone()
        return dict(r._mapping) if r else None
    except Exception as e:
        log.debug("evidence_pack query failed: %s", e)
        _rollback(conn)
        return None


def _all(conn, sql: str, **params) -> list[dict]:
    try:
        return [dict(r._mapping) for r in conn.execute(text(sql), params).fetchall()]
    except Exception as e:
        log.debug("evidence_pack query failed: %s", e)
        _rollback(conn)
        return []


# ---------------------------------------------------------------- street (independent)
def _street(conn, sym: str, anchor: str, lookback_days: int = 90) -> dict | None:
    now = _one(conn, """
        SELECT consensus_rating, buy_count, hold_count, sell_count, target_mean, run_ts
          FROM sell_side_ratings WHERE symbol=:s AND run_ts <= :a
         ORDER BY run_ts DESC LIMIT 1""", s=sym, a=anchor)
    if not now:
        return None
    prior = _one(conn, """
        SELECT consensus_rating, buy_count, hold_count, sell_count, target_mean
          FROM sell_side_ratings
         WHERE symbol=:s AND run_ts <= (CAST(:a AS timestamptz) - CAST(:lb AS interval))
         ORDER BY run_ts DESC LIMIT 1""", s=sym, a=anchor, lb=f"{lookback_days} days")
    out: dict[str, Any] = {
        "consensus_rating": now.get("consensus_rating"),
        "buy_hold_sell": [now.get("buy_count"), now.get("hold_count"), now.get("sell_count")],
        "target_mean": now.get("target_mean"),
        "as_of": now.get("run_ts"),
    }
    if prior:
        b0, b1 = (prior.get("buy_count") or 0), (now.get("buy_count") or 0)
        out["buy_count_change_90d"] = b1 - b0
        t0, t1 = prior.get("target_mean"), now.get("target_mean")
        if t0 and t1:
            out["target_mean_change_pct_90d"] = round((t1 / t0 - 1.0) * 100, 1)
    return out


def _revisions(conn, sym: str, anchor: str, lookback_days: int = 90) -> dict | None:
    # revision_date is stored as TEXT -> cast both sides or Postgres rejects the interval compare
    rows = _all(conn, """
        SELECT direction, revision_pct FROM estimate_revisions
         WHERE symbol=:s AND CAST(revision_date AS date) <= CAST(:a AS date)
           AND CAST(revision_date AS date) >= (CAST(:a AS date) - CAST(:lb AS interval))""",
                s=sym, a=anchor, lb=f"{lookback_days} days")
    if not rows:
        return None
    up = sum(1 for r in rows if (r.get("direction") or "").lower().startswith("up"))
    dn = sum(1 for r in rows if (r.get("direction") or "").lower().startswith("down"))
    pcts = [float(r["revision_pct"]) for r in rows if r.get("revision_pct") is not None]
    return {"n_revisions_90d": len(rows), "up": up, "down": dn,
            "mean_revision_pct": round(sum(pcts) / len(pcts), 2) if pcts else None}


# ---------------------------------------------------------------- ownership (independent)
def _insider(conn, sym: str, anchor: str) -> dict | None:
    r = _one(conn, """
        SELECT net_buy_90d_usd, exec_buy_count, exec_sell_count, cluster_buy_flag,
               buy_sell_ratio, run_ts
          FROM insider_signals WHERE symbol=:s AND run_ts <= :a
         ORDER BY run_ts DESC LIMIT 1""", s=sym, a=anchor)
    return r or None


def _institutional(conn, sym: str, anchor: str) -> dict | None:
    """13F flow. PIT keys on filing_date (public date), never period_date."""
    rows = _all(conn, """
        SELECT change_shares, pct_outstanding FROM institutional_ownership
         WHERE symbol=:s AND filing_date <= :a
           AND period_date = (SELECT MAX(period_date) FROM institutional_ownership
                               WHERE symbol=:s AND filing_date <= :a)""", s=sym, a=anchor)
    if not rows:
        return None
    inc = sum(1 for r in rows if (r.get("change_shares") or 0) > 0)
    dec = sum(1 for r in rows if (r.get("change_shares") or 0) < 0)
    net = sum(float(r.get("change_shares") or 0) for r in rows)
    return {"n_holders": len(rows), "increasing": inc, "decreasing": dec, "net_change_shares": net}


# ---------------------------------------------------------------- positioning (independent)
def _short(conn, sym: str, anchor: str) -> dict | None:
    si = _one(conn, """
        SELECT current_short_interest, previous_short_interest, days_to_cover, settlement_date
          FROM finra_short_interest WHERE symbol=:s AND settlement_date <= :a
         ORDER BY settlement_date DESC LIMIT 1""", s=sym, a=anchor)
    dv = _one(conn, """
        SELECT AVG(CASE WHEN total_volume > 0 THEN short_volume::float / total_volume END) AS short_vol_ratio,
               COUNT(*) AS n_days
          FROM finra_daily_short_volume
         WHERE symbol=:s AND date <= :a AND date >= (CAST(:a AS date) - CAST('30 days' AS interval))""",
              s=sym, a=anchor)
    ftd = _one(conn, """
        SELECT SUM(quantity) AS ftd_qty FROM sec_fails_to_deliver
         WHERE symbol=:s AND settlement_date <= :a
           AND settlement_date >= (CAST(:a AS date) - CAST('30 days' AS interval))""", s=sym, a=anchor)
    out: dict[str, Any] = {}
    if si:
        out["short_interest"] = si.get("current_short_interest")
        out["days_to_cover"] = si.get("days_to_cover")
        cur, prev = si.get("current_short_interest"), si.get("previous_short_interest")
        if cur and prev:
            out["short_interest_change_pct"] = round((float(cur) / float(prev) - 1.0) * 100, 1)
        out["as_of"] = si.get("settlement_date")
    if dv and dv.get("short_vol_ratio") is not None:
        out["avg_short_volume_ratio_30d"] = round(float(dv["short_vol_ratio"]), 3)
    if ftd and ftd.get("ftd_qty"):
        out["fails_to_deliver_30d"] = float(ftd["ftd_qty"])
    return out or None


def _options(conn, sym: str, anchor: str) -> dict | None:
    return _one(conn, """
        SELECT score, label, put_call_volume_ratio, net_premium_score, run_ts
          FROM options_flow_sentiment_scores WHERE symbol=:s AND run_ts <= :a
         ORDER BY run_ts DESC LIMIT 1""", s=sym, a=anchor)


# ---------------------------------------------------------------- macro + media (independent)
def _layer_a(conn, sym: str, anchor: str) -> dict | None:
    """Layer A macro-factor tilt — built + validated but never read by any live analyst."""
    return _one(conn, """
        SELECT tilt_z, regime, as_of FROM macro_factor_tilt
         WHERE symbol=:s AND as_of <= :a ORDER BY as_of DESC LIMIT 1""", s=sym, a=anchor)


def _news(conn, sym: str, anchor: str, lookback_days: int = 90) -> dict | None:
    """Material news events. PIT keys on the ARTICLE's published_at, NOT classified_at
    (classification ran later; using classified_at would leak)."""
    rows = _all(conn, """
        SELECT e.event_type, e.severity
          FROM news_events e
          JOIN news_event_symbol_link l ON l.article_id = e.article_id
          JOIN news_articles_raw a ON a.id = e.article_id
         WHERE l.symbol = :s
           AND e.is_material::int = 1
           AND a.published_at IS NOT NULL
           AND a.published_at::timestamptz <= CAST(:a AS timestamptz)
           AND a.published_at::timestamptz >= (CAST(:a AS timestamptz) - CAST(:lb AS interval))
         LIMIT 40""", s=sym, a=anchor, lb=f"{lookback_days} days")
    if not rows:
        return None
    kinds: dict[str, int] = {}
    for r in rows:
        k = str(r.get("event_type") or "other")
        kinds[k] = kinds.get(k, 0) + 1
    sev = [str(r.get("severity") or "").lower() for r in rows]
    return {"n_material_events_90d": len(rows), "event_types": kinds,
            "high_severity": sum(1 for s in sev if s in ("high", "severe", "critical"))}


# ---------------------------------------------------------------- public API
def build_pack(conn, sym: str, anchor: str) -> dict:
    """ONE PIT dict of INDEPENDENT (non-self-reported) evidence, every source bounded `<= anchor`.

    Returns only the sections that have data, so the LLM prompt stays compact and we can measure
    coverage. Never raises — a failing source is simply absent.
    """
    pack: dict[str, Any] = {}
    for key, fn in (
        ("street_ratings", _street),
        ("analyst_revisions", _revisions),
        ("insider_activity", _insider),
        ("institutional_13f", _institutional),
        ("short_positioning", _short),
        ("options_flow", _options),
        ("macro_factor_tilt", _layer_a),
        ("material_news", _news),
    ):
        try:
            v = fn(conn, sym, anchor)
        except Exception as e:
            log.debug("evidence_pack %s failed for %s@%s: %s", key, sym, anchor, e)
            v = None
        if v:
            pack[key] = v
    return pack


def coverage(conn, symbols: list[str], anchor: str) -> dict:
    """How many names have each independent source at this anchor (feasibility before spend)."""
    counts: dict[str, int] = {}
    for s in symbols:
        for k in build_pack(conn, s, anchor):
            counts[k] = counts.get(k, 0) + 1
    return {"anchor": anchor, "n_symbols": len(symbols), "coverage": counts}


def audit_pit(conn, sym: str, anchor: str) -> dict:
    """Leak assert: no returned timestamp may post-date the anchor."""
    from datetime import datetime, timezone
    ad = datetime.strptime(anchor, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    pack = build_pack(conn, sym, anchor)
    bad = []
    def _walk(prefix, obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                _walk(f"{prefix}.{k}", v)
        elif hasattr(obj, "year"):  # date/datetime
            try:
                dt = obj if getattr(obj, "tzinfo", None) else obj.replace(tzinfo=timezone.utc)
                if hasattr(dt, "hour"):
                    if dt > ad:
                        bad.append((prefix, str(obj)))
                elif datetime(dt.year, dt.month, dt.day, tzinfo=timezone.utc) > ad:
                    bad.append((prefix, str(obj)))
            except Exception:
                pass
    _walk("pack", pack)
    return {"symbol": sym, "anchor": anchor, "sources": sorted(pack.keys()),
            "leaks": bad, "ok": not bad}


if __name__ == "__main__":
    import json
    import sys
    from ..db import get_engine
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    a = sys.argv[1] if len(sys.argv) > 1 else "2025-09-02"
    syms = (sys.argv[2].split(",") if len(sys.argv) > 2 else ["AAPL", "MTZ", "ILMN"])
    with get_engine().connect() as c:
        for s in syms:
            print(f"--- {s} @ {a}")
            print(json.dumps(build_pack(c, s, a), indent=2, default=str))
            print("PIT audit:", json.dumps(audit_pit(c, s, a), default=str))
