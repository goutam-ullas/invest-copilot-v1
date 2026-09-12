"""Authored-conviction coverage, per holding (Portfolio tab, 2026-09-07).

The Portfolio tab is the surface for the north star: the share of a person's
money under a view they have written down. That is a per-holding fact, so
it is a table: each holding with its weight, the read's headline figures
(newest print, what the price needs), and the person's recorded view with
its date and revisit condition, or none. Everything here is read from
persisted rows; nothing runs the kernel or a model.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _positions(conn, user_id: str) -> list[dict]:
    rows = conn.execute(text("""SELECT symbol, SUM(qty) AS qty, SUM(mkt_value) AS mkt_value,
                                       SUM(CASE WHEN avg_cost IS NOT NULL AND qty IS NOT NULL THEN avg_cost * qty ELSE 0 END) AS cost
                                FROM portfolio_positions WHERE user_id = :u AND symbol IS NOT NULL
                                GROUP BY symbol"""), {"u": user_id}).fetchall()
    out = []
    for sym, qty, mv, cost in rows:
        sym = str(sym or "").strip().upper()
        if not sym:
            continue
        mv = float(mv or 0.0)
        cost = float(cost or 0.0)
        out.append({"symbol": sym, "qty": float(qty or 0.0), "mkt_value": mv,
                    "unrealized_pnl_pct": ((mv / cost - 1.0) * 100.0) if cost > 0 and mv > 0 else None})
    return out


def _structures(conn, symbols: list[str], region: str) -> dict[str, dict]:
    if not symbols:
        return {}
    from .store import latest_structure
    out = {}
    for s in symbols:
        try:
            row = latest_structure(conn, s, region)
        except Exception:
            conn.rollback()
            row = None
        if row:
            out[s] = {"version": row.get("version"), "status": row.get("status"), "reviewed_by": row.get("reviewed_by")}
    return out


def _last_prints(conn, symbols: list[str], region: str) -> dict[str, str]:
    if not symbols:
        return {}
    try:
        rows = conn.execute(text("""SELECT symbol, MAX(period_end) FROM driver_kpi_observations
                                    WHERE region = :r AND symbol IN :syms GROUP BY symbol""").bindparams(
            __import__("sqlalchemy").bindparam("syms", expanding=True)), {"r": region, "syms": symbols}).fetchall()
        return {r[0]: str(r[1])[:10] for r in rows if r[1]}
    except Exception:
        conn.rollback()
        return {}


def _contexts(conn, symbols: list[str], region: str) -> dict[str, dict]:
    """The newest persisted consultation context per symbol: spot, at-trend
    price and the common growth delta the read printed."""
    out: dict[str, dict] = {}
    for s in symbols:
        try:
            row = conn.execute(text("""SELECT basis_json, value, as_of FROM driver_values
                                       WHERE symbol = :s AND region = :r AND driver_id = '__context__'
                                       ORDER BY run_ts DESC, id DESC LIMIT 1"""), {"s": s, "r": region}).fetchone()
        except Exception:
            conn.rollback()
            row = None
        if not row:
            continue
        b = row[0]
        b = json.loads(b) if isinstance(b, str) else (b or {})
        out[s] = {"spot": row[1], "as_of": str(row[2])[:10] if row[2] else None,
                  "common_growth_delta": b.get("common_growth_delta"), "trend_price": b.get("trend_price")}
    return out


def _views(user_id: str, symbols: list[str], region: str) -> dict[str, dict]:
    from ..examined_conviction import list_examined_convictions
    out: dict[str, dict] = {}
    for s in symbols:
        try:
            r = list_examined_convictions(user_id, s, region=region, limit=1) or {}
            rows = r.get("convictions") or []
        except Exception:
            rows = []
        if rows:
            c = rows[0]
            out[s] = {"stance": c.get("stance_action") or c.get("stance"), "reason": c.get("reason"),
                      "created_at": str(c.get("created_at") or "")[:10], "revisit": c.get("revisit_condition"),
                      "repriced": c.get("repriced_value")}
    return out


def conviction_coverage(user_id: str, region: str = "us", *, conn=None) -> dict[str, Any]:
    """{ok, holdings: [...], coverage: {n_holdings, n_with_view, money_pct}}.
    Holdings sorted by weight. Never raises."""
    if not user_id:
        return {"ok": False, "reason": "no user"}
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        pos = _positions(conn, user_id)
        total = sum(p["mkt_value"] for p in pos) or 0.0
        syms = [p["symbol"] for p in pos]
        st = _structures(conn, syms, region)
        prints = _last_prints(conn, syms, region)
        ctx = _contexts(conn, syms, region)
        views = _views(user_id, syms, region)
        from .book import rests_on, shared_dependencies
        holdings = []
        for p in pos:
            s = p["symbol"]
            c = ctx.get(s) or {}
            v = views.get(s)
            try:
                ro = rests_on(conn, s, region, user_id=user_id) if st.get(s) else None
            except Exception:
                ro = None
            holdings.append({
                # What the Price Needs, release 3: the driver the price rests on and its bar.
                "rests_on": ro,
                "symbol": s, "qty": p["qty"], "mkt_value": p["mkt_value"],
                "weight_pct": (p["mkt_value"] / total * 100.0) if total else None,
                "unrealized_pnl_pct": p["unrealized_pnl_pct"],
                "structure": st.get(s),
                "last_print": prints.get(s),
                "read": ({"as_of": c.get("as_of"), "spot": c.get("spot"), "trend_price": c.get("trend_price"),
                          "common_growth_delta": c.get("common_growth_delta")} if c else None),
                "view": v,
            })
        holdings.sort(key=lambda h: -(h["weight_pct"] or 0.0))
        with_view = [h for h in holdings if h["view"]]
        money = sum(h["mkt_value"] for h in with_view)
        try:
            shared = shared_dependencies(conn, holdings, region)
        except Exception:
            shared = []
        return {"ok": True, "holdings": holdings, "shared_dependencies": shared,
                "coverage": {"n_holdings": len(holdings), "n_with_view": len(with_view),
                             "money_pct": (money / total * 100.0) if total else 0.0,
                             "n_with_read": sum(1 for h in holdings if h["structure"])}}
    except Exception as e:
        log.exception("conviction_coverage: %s", e)
        return {"ok": False, "error": str(e)[:160]}
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass
