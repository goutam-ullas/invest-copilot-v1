"""
Market breadth + sector rotation — computed ON-DEMAND from screen_results.

Why screen_results and not market_price_daily: only ~158 symbols in
market_price_daily are fresh in the last 5 days and the sector ETFs are weeks
stale, so it can't power a CURRENT market-wide read. screen_results is refreshed
daily (02:00 UTC) and covers ~500 liquid US names with `mom_12m`, `score_momentum`,
and `sector`.

Important: screen_results.`price` is carried forward (identical across runs), so
intraday advance/decline is NOT recoverable from it. We therefore measure TREND
BREADTH — the share of names in positive 12-month momentum — and rank sectors by
momentum. That's an honest "how broad is the uptrend / what's leading" read, not
an intraday A/D line. The universe is the ~500 most liquid screened names —
callers should label it as such, not "the whole market".

Both functions take an open `conn`, never raise, and return a plain dict.
"""
from __future__ import annotations

import logging
import statistics

from sqlalchemy import text

log = logging.getLogger(__name__)


def _date_str(run_ts) -> str | None:
    if run_ts is None:
        return None
    return run_ts.isoformat()[:10] if hasattr(run_ts, "isoformat") else str(run_ts)[:10]


def _latest_run(conn):
    row = conn.execute(text(
        "SELECT run_ts FROM screen_results ORDER BY run_ts DESC LIMIT 1"
    )).fetchone()
    return row[0] if row else None


def compute_breadth(conn) -> dict:
    """Trend breadth across the latest screener run: share of names in positive
    12-month momentum + momentum-score distribution. {available: False} when no
    screener data."""
    try:
        latest = _latest_run(conn)
        if latest is None:
            return {"available": False}
        rows = conn.execute(text(
            "SELECT mom_12m, score_momentum FROM screen_results WHERE run_ts = :rt"
        ), {"rt": latest}).fetchall()
        if not rows:
            return {"available": False}

        n = len(rows)
        moms = [r[0] for r in rows if r[0] is not None]
        smoms = [r[1] for r in rows if r[1] is not None]
        pos_mom = sum(1 for m in moms if m > 0)
        pct_pos = round(pos_mom / len(moms) * 100, 1) if moms else None

        read = None
        if pct_pos is not None:
            label = ("broad uptrend" if pct_pos >= 65
                     else "narrow / weak" if pct_pos <= 40 else "mixed")
            read = f"{label} — {pct_pos:.0f}% of the ~{n} names we track are in positive 12-month momentum"

        return {
            "available": True, "as_of": _date_str(latest), "universe_count": n,
            "pct_positive_mom_12m": pct_pos,
            "median_mom_12m": round(statistics.median(moms), 3) if moms else None,
            "median_score_momentum": round(statistics.median(smoms), 1) if smoms else None,
            "read": read,
            "note": "Trend breadth = share of names in positive 12-month momentum (not an intraday advance/decline line).",
        }
    except Exception as e:
        log.warning("compute_breadth failed: %s", e)
        return {"available": False, "error": str(e)}


def compute_sector_rotation(conn) -> dict:
    """Rank sectors by momentum (median score_momentum, fallback median mom_12m)
    from the latest screener run, with each sector's trend breadth. Returns
    ranked sectors + leading/lagging shortlists."""
    try:
        latest = _latest_run(conn)
        if latest is None:
            return {"available": False}
        rows = conn.execute(text(
            "SELECT sector, mom_12m, score_momentum FROM screen_results WHERE run_ts = :rt"
        ), {"rt": latest}).fetchall()

        by_sector: dict = {}
        for sector, mom, smom in rows:
            if not sector or sector == "Unknown":
                continue
            d = by_sector.setdefault(sector, {"moms": [], "smoms": [], "n": 0})
            d["n"] += 1
            if mom is not None:
                d["moms"].append(mom)
            if smom is not None:
                d["smoms"].append(smom)
        if not by_sector:
            return {"available": False}

        sectors = []
        for sec, d in by_sector.items():
            sectors.append({
                "sector": sec, "count": d["n"],
                "median_mom_12m": round(statistics.median(d["moms"]), 3) if d["moms"] else None,
                "median_score_momentum": round(statistics.median(d["smoms"]), 1) if d["smoms"] else None,
                "pct_positive_mom_12m": round(sum(1 for m in d["moms"] if m > 0) / len(d["moms"]) * 100, 1) if d["moms"] else None,
            })

        def _key(s):
            if s["median_score_momentum"] is not None:
                return s["median_score_momentum"]
            return s["median_mom_12m"] if s["median_mom_12m"] is not None else -999.0

        sectors.sort(key=_key, reverse=True)
        for i, s in enumerate(sectors, 1):
            s["rank"] = i

        return {
            "available": True, "as_of": _date_str(latest),
            "sectors": sectors,
            "leading": [s["sector"] for s in sectors[:3]],
            "lagging": [s["sector"] for s in sectors[-3:]][::-1],
            "note": "Sectors ranked by median momentum across the names we track; not intraday performance.",
        }
    except Exception as e:
        log.warning("compute_sector_rotation failed: %s", e)
        return {"available": False, "error": str(e)}
