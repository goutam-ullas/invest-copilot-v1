# app/engines/equity_grants.py
"""Equity-grant (RSU / option / ESPP) tracking + unvested-concentration math.

Tech-worker portfolios are dominated by employer equity that vests over years;
the broker only reports what's *already* vested-and-held, so the user's true
single-name concentration is understated. This engine stores user-entered
grants (see migration v20260617_0186) and computes "true exposure" — broker
holdings PLUS the unvested portion (total - vested) of any grants — so the
portfolio review can flag concentration the broker number hides.

Conventions: entry points return dicts and never raise; per-symbol helpers
return None / safe defaults. Gated by EQUITY_GRANTS_ENABLED (default on — a
no-op for anyone without grants).
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text

from ..db import get_engine
from ..data.exchange_registry import get_region_for_symbol

log = logging.getLogger(__name__)

EQUITY_GRANTS_ENABLED = os.getenv("EQUITY_GRANTS_ENABLED", "1").lower() in ("1", "true", "yes")
# A grant materially changes the picture only when unvested shares push the
# true weight this many points above the broker-reported weight.
GRANT_CONCENTRATION_MIN_DELTA_PCT = float(os.getenv("GRANT_CONCENTRATION_MIN_DELTA_PCT", "3.0"))
# True-weight thresholds that warrant a flag (mirror portfolio_review bands).
GRANT_CONCENTRATION_FLAG_PCT = float(os.getenv("GRANT_CONCENTRATION_FLAG_PCT", "15.0"))


def _f(v, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


# ── CRUD ────────────────────────────────────────────────────────────────────

def list_grants(user_id: str, account_id: str | None = None) -> list[dict]:
    """All grants for a user (optionally scoped to an account). Never raises."""
    uid = (user_id or "").strip()
    if not uid or not EQUITY_GRANTS_ENABLED:
        return []
    try:
        eng = get_engine()
        with eng.connect() as conn:
            sql = (
                "SELECT id, symbol, account_id, grant_type, total_shares, "
                "vested_shares, grant_date, vest_end_date, strike_price, notes "
                "FROM equity_grants WHERE user_id = :uid"
            )
            params: dict = {"uid": uid}
            if account_id:
                sql += " AND account_id = :acct"
                params["acct"] = account_id
            sql += " ORDER BY symbol ASC, id ASC"
            rows = conn.execute(text(sql), params).fetchall()
        return [dict(r._mapping) for r in rows]
    except Exception as e:
        log.warning("list_grants(%s) failed: %s", uid, e)
        return []


def upsert_grant(user_id: str, payload: dict) -> dict | None:
    """Insert (no id) or update (with id) one grant. Returns the row, or None.
    Validates symbol + total_shares; clamps vested to [0, total]."""
    uid = (user_id or "").strip()
    if not uid or not EQUITY_GRANTS_ENABLED or not isinstance(payload, dict):
        return None
    sym = str(payload.get("symbol") or "").strip().upper()
    total = _f(payload.get("total_shares"))
    if not sym or total <= 0:
        return None
    vested = max(0.0, min(_f(payload.get("vested_shares")), total))
    grant_type = str(payload.get("grant_type") or "rsu").strip().lower()
    if grant_type not in ("rsu", "option", "espp"):
        grant_type = "rsu"
    fields = {
        "symbol": sym,
        "account_id": str(payload.get("account_id") or "PRIMARY"),
        "grant_type": grant_type,
        "total_shares": total,
        "vested_shares": vested,
        "grant_date": (str(payload.get("grant_date")) or None) if payload.get("grant_date") else None,
        "vest_end_date": (str(payload.get("vest_end_date")) or None) if payload.get("vest_end_date") else None,
        "strike_price": _f(payload.get("strike_price")) or None,
        "notes": (str(payload.get("notes"))[:500]) if payload.get("notes") else None,
    }
    grant_id = payload.get("id")
    try:
        eng = get_engine()
        is_sqlite = eng.dialect.name == "sqlite"
        now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"
        with eng.connect() as conn:
            if grant_id:
                conn.execute(text(f"""
                    UPDATE equity_grants SET
                      symbol=:symbol, account_id=:account_id, grant_type=:grant_type,
                      total_shares=:total_shares, vested_shares=:vested_shares,
                      grant_date=:grant_date, vest_end_date=:vest_end_date,
                      strike_price=:strike_price, notes=:notes, updated_at={now_expr}
                    WHERE id=:gid AND user_id=:uid
                """), {**fields, "gid": grant_id, "uid": uid})
                out_id = grant_id
            else:
                res = conn.execute(text(f"""
                    INSERT INTO equity_grants
                      (user_id, symbol, account_id, grant_type, total_shares,
                       vested_shares, grant_date, vest_end_date, strike_price, notes,
                       created_at, updated_at)
                    VALUES
                      (:uid, :symbol, :account_id, :grant_type, :total_shares,
                       :vested_shares, :grant_date, :vest_end_date, :strike_price, :notes,
                       {now_expr}, {now_expr})
                    {"" if is_sqlite else "RETURNING id"}
                """), {**fields, "uid": uid})
                out_id = res.lastrowid if is_sqlite else res.scalar()
            conn.commit()
        return {"id": out_id, "user_id": uid, **fields}
    except Exception as e:
        log.warning("upsert_grant(%s, %s) failed: %s", uid, sym, e)
        return None


def delete_grant(user_id: str, grant_id) -> bool:
    uid = (user_id or "").strip()
    if not uid or not grant_id:
        return False
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text(
                "DELETE FROM equity_grants WHERE id=:gid AND user_id=:uid"
            ), {"gid": grant_id, "uid": uid})
            conn.commit()
        return True
    except Exception as e:
        log.warning("delete_grant(%s, %s) failed: %s", uid, grant_id, e)
        return False


# ── Exposure math ─────────────────────────────────────────────────────────────

def _latest_price(conn, symbol: str) -> float | None:
    try:
        reg = get_region_for_symbol(symbol) or "us"
        row = conn.execute(text("""
            SELECT close FROM market_price_daily
            WHERE symbol = :sym AND COALESCE(region,'us') = COALESCE(:reg,'us')
              AND close IS NOT NULL
            ORDER BY ts DESC LIMIT 1
        """), {"sym": symbol, "reg": reg}).fetchone()
        return float(row[0]) if row and row[0] is not None else None
    except Exception:
        return None


def compute_grant_exposure(user_id: str, holdings: list[dict], total_value: float) -> dict:
    """
    "True exposure" = broker holdings + the UNVESTED share-equivalent of grants.

    Only RSU/ESPP unvested shares count as share-equivalents (options are
    contingent on strike → excluded from the share-count in v1). The vested
    portion is assumed already in `holdings`, so we never double-count it.

    Returns ``{ok, by_symbol: {SYM: {...}}, adjusted_total, total_unvested_value}``.
    Never raises. Empty when disabled or the user has no grants.
    """
    if not EQUITY_GRANTS_ENABLED:
        return {"ok": True, "by_symbol": {}, "adjusted_total": total_value, "total_unvested_value": 0.0}
    grants = list_grants(user_id)
    if not grants:
        return {"ok": True, "by_symbol": {}, "adjusted_total": total_value, "total_unvested_value": 0.0}

    held = {}
    for h in holdings or []:
        s = str(h.get("symbol") or "").strip().upper()
        if not s:
            continue
        held[s] = {
            "mkt_value": _f(h.get("mkt_value")),
            "qty": _f(h.get("qty")),
            "broker_weight": _f(h.get("current_weight")),
        }

    # Aggregate unvested share-equivalents per symbol.
    agg: dict[str, float] = {}
    for g in grants:
        if str(g.get("grant_type") or "rsu").lower() == "option":
            continue  # contingent — excluded from share-count in v1
        s = str(g.get("symbol") or "").strip().upper()
        if not s:
            continue
        unvested = max(0.0, _f(g.get("total_shares")) - _f(g.get("vested_shares")))
        if unvested > 0:
            agg[s] = agg.get(s, 0.0) + unvested

    if not agg:
        return {"ok": True, "by_symbol": {}, "adjusted_total": total_value, "total_unvested_value": 0.0}

    by_symbol: dict[str, dict] = {}
    total_unvested_value = 0.0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            for sym, unvested_shares in agg.items():
                # Price: prefer the held position's derived price, else market data.
                price = None
                hh = held.get(sym)
                if hh and hh["qty"] > 0 and hh["mkt_value"] > 0:
                    price = hh["mkt_value"] / hh["qty"]
                if price is None:
                    price = _latest_price(conn, sym)
                if price is None or price <= 0:
                    continue
                unvested_value = unvested_shares * price
                total_unvested_value += unvested_value
                by_symbol[sym] = {
                    "unvested_shares": round(unvested_shares, 4),
                    "unvested_value": round(unvested_value, 2),
                    "broker_value": round(hh["mkt_value"], 2) if hh else 0.0,
                    "price": round(price, 4),
                }
    except Exception as e:
        log.warning("compute_grant_exposure(%s) failed: %s", user_id, e)
        return {"ok": False, "by_symbol": {}, "adjusted_total": total_value, "total_unvested_value": 0.0}

    adjusted_total = (total_value or 0.0) + total_unvested_value
    for sym, d in by_symbol.items():
        true_value = d["broker_value"] + d["unvested_value"]
        d["true_value"] = round(true_value, 2)
        d["true_weight"] = round(100.0 * true_value / adjusted_total, 2) if adjusted_total > 0 else 0.0
        d["broker_weight"] = round(100.0 * d["broker_value"] / total_value, 2) if total_value > 0 else 0.0

    return {
        "ok": True,
        "by_symbol": by_symbol,
        "adjusted_total": round(adjusted_total, 2),
        "total_unvested_value": round(total_unvested_value, 2),
    }
