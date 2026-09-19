"""Relative context for the gap (register 78, phase 3, 2026-09-14): the name's
own trailing EV/EBITDA against its ten-year median, its sector peers' median,
and the themes the theme engine places it in with each theme basket's median
multiple. Descriptive, deterministic, no model call. A premium the name's own
history does not show but its theme basket does is the theme's, not the
company's; the block says where the multiple sits, never whether it is
deserved.

EBITDA here is the cash one the kernel prices (operating income plus D&A with
acquired-intangibles amortization added beside bare Depreciation), so the
multiple is on the same footing as the read.
"""
from __future__ import annotations

import json
import logging
import statistics as st
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from .observations import d_and_a_series, xbrl_series

log = logging.getLogger(__name__)

MAX_YEARS = 10
_DEBT = ["LongTermDebt", "LongTermDebtNoncurrent", "DebtCurrent", "LongTermDebtAndCapitalLeaseObligations"]
_CASH = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"]
_SHARES = ["CommonStockSharesOutstanding", "WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"]

_CURATED_PEERS: dict[str, dict[str, Any]] = {
    # UBER is a mobility/delivery marketplace with scaled platform economics.
    # Broad same-sector matching can pull unrelated software and semiconductor
    # names into the read, which is less useful than a smaller coherent set.
    "UBER": {"label": "Platform peers", "symbols": ["DASH", "LYFT", "ABNB", "BKNG", "EXPE", "MELI", "CPNG"]},
}


def _fy_values(conn, symbol: str, concepts: list[str]) -> dict[str, float]:
    """{period_end: value} at fiscal year ends, the first concept with rows winning."""
    for c in concepts:
        try:
            rows = conn.execute(text("SELECT period_end, MAX(value) FROM company_facts WHERE symbol = :s AND fp = 'FY' AND concept = :c "
                                     "AND value IS NOT NULL GROUP BY period_end ORDER BY period_end DESC LIMIT :n"),
                                {"s": symbol.upper(), "c": c, "n": MAX_YEARS + 1}).fetchall()
        except Exception:
            conn.rollback()
            rows = []
        if rows:
            return {str(r[0])[:10]: float(r[1]) for r in rows}
    return {}


def _close_on_or_before(conn, symbol: str, region: str, day: str) -> float | None:
    try:
        row = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol = :s AND region = :r AND ts <= :d ORDER BY ts DESC LIMIT 1"),
                           {"s": symbol.upper(), "r": region, "d": day + " 23:59:59"}).fetchone()
        return float(row[0]) if row and row[0] else None
    except Exception:
        conn.rollback()
        return None


def ebitda_by_fy(conn, symbol: str) -> dict[str, float]:
    """Cash EBITDA per fiscal year: operating income plus D&A (merged, with amortization)."""
    oi = xbrl_series(symbol, conn, "operating_income")["annual"]
    da = d_and_a_series(symbol, conn)["annual"]
    out = {}
    for pe, f in oi.items():
        d = da.get(pe)
        out[pe] = float(f["value"]) + (float(d["value"]) if d else 0.0)
    return out


def split_adjusted(shares: dict[str, float]) -> dict[str, float]:
    """Share counts on today's share basis: a year-to-year jump in the filed
    count of more than 1.5x (a 2:1, 4:1, 7:1, 10:1 split, never restated in
    the facts) multiplies every older year by the rounded factor, so the
    split-adjusted close history and the count agree."""
    keys = sorted(shares, reverse=True)
    out: dict[str, float] = {}
    factor = 1.0
    prev = None
    for pe in keys:
        v = float(shares[pe])
        if prev is not None and v > 0 and prev / (v * factor) >= 1.5:
            factor *= round(prev / (v * factor))
        out[pe] = v * factor
        prev = out[pe]
    return out


def multiple_history(conn, symbol: str, region: str = "us", spot: float | None = None) -> dict[str, Any]:
    """Trailing EV/EBITDA at each fiscal year end (close on that day times the
    period-end share count, plus debt less cash, over that year's EBITDA) and
    today's on the latest fiscal year. Years with EBITDA at or below zero are
    skipped and counted."""
    sym = symbol.upper()
    ebitda = ebitda_by_fy(conn, sym)
    shares, debt, cash = _fy_values(conn, sym, _SHARES), _fy_values(conn, sym, _DEBT), _fy_values(conn, sym, _CASH)
    years: list[dict] = []
    skipped = 0
    # Closes are split-adjusted; filed share counts are not. Walking newest to
    # oldest, a count that drops by more than a third against the newer year
    # (net of buybacks) is a split; older counts are scaled by its factor.
    adj = split_adjusted(shares)
    for pe in sorted(ebitda, reverse=True)[:MAX_YEARS]:
        e = ebitda[pe]
        sh = adj.get(pe)
        if e <= 0 or not sh:
            skipped += 1
            continue
        px = _close_on_or_before(conn, sym, region, pe)
        if not px:
            continue
        ev = px * sh + (debt.get(pe) or 0.0) - (cash.get(pe) or 0.0)
        years.append({"fy": pe, "multiple": round(ev / e, 1)})
    out: dict[str, Any] = {"years": years, "skipped_years": skipped, "n": len(years)}
    if years:
        vals = [y["multiple"] for y in years]
        out["median"] = round(st.median(vals), 1)
        out["low"], out["high"] = min(vals), max(vals)
    latest = max(ebitda) if ebitda else None
    if latest and spot and ebitda[latest] > 0 and shares.get(latest):
        ev_now = float(spot) * shares[latest] + (debt.get(latest) or 0.0) - (cash.get(latest) or 0.0)
        out["current"] = round(ev_now / ebitda[latest], 1)
        out["current_basis"] = f"today's price on FY{latest[:4]} EBITDA"
    return out


def _current_multiple(conn, symbol: str, region: str) -> float | None:
    px = None
    try:
        row = conn.execute(text("SELECT close FROM market_price_daily WHERE symbol = :s AND region = :r ORDER BY ts DESC LIMIT 1"),
                           {"s": symbol.upper(), "r": region}).fetchone()
        px = float(row[0]) if row and row[0] else None
    except Exception:
        conn.rollback()
    if not px:
        return None
    m = multiple_history(conn, symbol, region, spot=px)
    return m.get("current")


def peer_multiples(conn, symbol: str, region: str = "us", max_peers: int = 12) -> dict[str, Any]:
    """The sector peer set's current EV/EBITDA: median, count, and each name."""
    sym = symbol.upper()
    curated = _CURATED_PEERS.get(sym)
    if curated:
        peers = [p for p in curated["symbols"] if p and p.upper() != sym][:max_peers]
        peer_label = str(curated.get("label") or "Business peers")
        peer_basis = "curated business-model peers"
    else:
        try:
            from ..comps_engine import build_peer_group
            peers = [p for p in build_peer_group(symbol, conn, max_peers=max_peers) if p and p.upper() != sym]
        except Exception as e:
            log.debug("peers %s: %s", symbol, e)
            peers = []
        peer_label = "Sector peers"
        peer_basis = "same-sector market-cap peer set"
    rows = []
    for p in peers:
        m = _current_multiple(conn, p, region)
        if m is not None and 0 < m < 200:
            rows.append({"symbol": p, "multiple": m})
    out: dict[str, Any] = {"n": len(rows), "names": rows, "peers_considered": len(peers), "label": peer_label, "basis": peer_basis}
    if rows:
        out["median"] = round(st.median([r["multiple"] for r in rows]), 1)
    return out


def theme_membership(conn, symbol: str, region: str = "us") -> list[dict[str, Any]]:
    """The themes the theme engine places the name in (its newest analysis per
    theme), the role it gives the name, the basket's size and the basket's
    median current multiple."""
    sym = symbol.upper()
    try:
        rows = conn.execute(text("""
            SELECT t.theme_slug, t.theme, t.as_of, t.payload_json FROM theme_exposure_analyses t
            JOIN (SELECT theme_slug, MAX(as_of) AS as_of FROM theme_exposure_analyses GROUP BY theme_slug) n
              ON n.theme_slug = t.theme_slug AND n.as_of = t.as_of""")).fetchall()
    except Exception:
        conn.rollback()
        return []
    out = []
    for slug, theme, as_of, payload in rows:
        try:
            p = payload if isinstance(payload, dict) else json.loads(payload or "{}")
        except Exception:
            continue
        basket = []
        role = None
        for key, word in (("pure_play", "pure play"), ("second_order", "second order")):
            for item in p.get(key) or []:
                t = str(item.get("resolved_ticker") or item.get("ticker") or "").upper()
                if not t:
                    continue
                basket.append(t)
                if t == sym:
                    role = word
        if not role:
            continue
        mults = []
        for t in basket[:20]:
            if t == sym:
                continue
            m = _current_multiple(conn, t, region)
            if m is not None and 0 < m < 200:
                mults.append(m)
        out.append({"theme": theme, "slug": slug, "as_of": str(as_of)[:10], "role": role, "n_names": len(basket),
                    "median_multiple": round(st.median(mults), 1) if mults else None, "n_priced": len(mults)})
    return out


def _state(current: float | None, ref: float | None) -> str:
    if current is None or ref is None:
        return "not observable"
    d = current / ref - 1.0
    if abs(d) <= 0.10:
        return "at"
    return "above" if d > 0 else "below"


def relative(conn, symbol: str, region: str = "us", spot: float | None = None) -> dict[str, Any]:
    """The block: own history, peers, themes, each with a positional word and a
    sentence. Never raises."""
    try:
        own = multiple_history(conn, symbol, region, spot=spot)
        peers = peer_multiples(conn, symbol, region)
        themes = theme_membership(conn, symbol, region)
        cur = own.get("current")
        lines: list[dict[str, Any]] = []
        if cur is not None and own.get("median") is not None:
            lines.append({"context": "own_history", "label": "Its own history", "current": cur, "reference": own["median"],
                          "state": _state(cur, own["median"]),
                          "detail": f"{cur:.1f}x trailing EV/EBITDA today against a {own['median']:.1f}x median over {own['n']} fiscal year-ends"
                                    + (f" ({own['low']:.1f}x to {own['high']:.1f}x)" if own.get("low") is not None else "")})
        if cur is not None and peers.get("median") is not None:
            peer_label = peers.get("label") or "Sector peers"
            lines.append({"context": "peers", "label": peer_label, "current": cur, "reference": peers["median"],
                          "state": _state(cur, peers["median"]),
                          "detail": f"{cur:.1f}x against a {peers['median']:.1f}x median across {peers['n']} {str(peer_label).lower()} ({', '.join(r['symbol'] for r in peers['names'][:6])}{'…' if peers['n'] > 6 else ''})"})
        for t in themes:
            if cur is not None and t.get("median_multiple") is not None:
                lines.append({"context": "theme", "label": f"Theme: {t['theme']}", "current": cur, "reference": t["median_multiple"],
                              "state": _state(cur, t["median_multiple"]),
                              "detail": f"{cur:.1f}x against a {t['median_multiple']:.1f}x median across {t['n_priced']} names the theme engine places in this theme ({t['role']}; analysis of {t['as_of']})"})
        text_ = None
        if lines:
            own_l = next((l for l in lines if l["context"] == "own_history"), None)
            th = [l for l in lines if l["context"] == "theme"]
            if own_l and own_l["state"] == "above" and th and all(l["state"] in ("at", "below") for l in th):
                text_ = "The multiple sits above the name's own history and at or below its theme basket: the premium reads as the theme's, not the company's alone."
            elif own_l and own_l["state"] == "above" and th and any(l["state"] == "above" for l in th):
                text_ = "The multiple sits above the name's own history and above its theme basket: a premium the theme does not account for."
            elif own_l and own_l["state"] == "at":
                text_ = "The multiple sits where the name's own history put it."
            elif own_l and own_l["state"] == "below":
                text_ = "The multiple sits below the name's own history."
        return {"own": own, "peers": peers, "themes": themes, "lines": lines, "text": text_,
                "basis": "trailing EV/EBITDA on cash EBITDA (operating income plus D&A); positional words within ten percent read as 'at'; no verdict"}
    except Exception as e:
        log.warning("relative(%s): %s", symbol, e)
        return {"lines": [], "basis": f"unavailable: {str(e)[:80]}"}
