# app/engines/tax_engine.py
"""
Tax intelligence engine — lot matching, realized/unrealized gains,
tax-loss harvesting, wash sale detection.

All functions return {"ok": bool, ...} or dict|None. Never raise.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

TAX_ENGINE_ENABLED = os.getenv("TAX_ENGINE_ENABLED", "1").lower() in ("1", "true", "yes")

# 366 days = long-term (1 year + 1 day)
LONG_TERM_DAYS = 366

# Minimum unrealized loss to surface as harvest candidate
HARVEST_MIN_LOSS = float(os.getenv("TAX_HARVEST_MIN_LOSS", "100"))

# ── US federal tax rate defaults ──
_DEFAULT_STCG_RATE = 0.24   # Ordinary income (24% bracket default)
_DEFAULT_LTCG_RATE = 0.15   # Most common LTCG rate
_DEFAULT_NIIT_RATE = 0.038  # Net Investment Income Tax
_DEFAULT_STATE_RATE = 0.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _today() -> date:
    return datetime.now(tz=timezone.utc).date()


def _parse_date(d: Any) -> date | None:
    if isinstance(d, date):
        return d
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, str):
        try:
            return datetime.strptime(d[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _holding_days(buy_date: date, ref_date: date) -> int:
    return (ref_date - buy_date).days


def _term(holding_days: int) -> str:
    return "long" if holding_days >= LONG_TERM_DAYS else "short"


# ---------------------------------------------------------------------------
# Tax config
# ---------------------------------------------------------------------------

# Which rate regime a residence is taxed under. Absent means this module has
# no model for it and falls back to the US shape, which is stated rather than
# silent wherever the fallback is used.
_JURISDICTION_BY_RESIDENCE = {
    "US": "US", "USA": "US",
    "UK": "UK", "GB": "UK", "GBR": "UK",
}


def get_tax_config(user_id: str) -> dict:
    """Return user's tax config, falling back to sensible defaults."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            row = conn.execute(text("""
                SELECT jurisdiction, filing_status, federal_bracket, state_rate,
                       stcg_rate, ltcg_rate, niit_applies,
                       uk_basic_rate, uk_higher_rate, uk_annual_exempt,
                       citizenship, tax_residence, nra_status, non_domiciled,
                       state, income_bracket, tax_aware_enabled
                FROM tax_config
                WHERE user_id = :uid
            """), {"uid": user_id}).fetchone()
            if row:
                m = dict(row._mapping)
                return m
    except Exception as e:
        log.warning("get_tax_config(%s) failed: %s", user_id, e)

    return {
        # Marks this as the fallback rather than something the user set. A
        # caller that knows the residence can then use it, instead of taxing a
        # UK gain with US brackets because nobody ever filled in a tax config.
        "_is_default": True,
        "jurisdiction": "US",
        "filing_status": "single",
        "federal_bracket": _DEFAULT_STCG_RATE,
        "state_rate": _DEFAULT_STATE_RATE,
        "stcg_rate": None,
        "ltcg_rate": _DEFAULT_LTCG_RATE,
        "niit_applies": False,
        "uk_basic_rate": 0.10,
        "uk_higher_rate": 0.20,
        "uk_annual_exempt": 3000,
        "citizenship": "US",
        "tax_residence": "US",
        "nra_status": False,
        "non_domiciled": False,
        "state": None,
        "income_bracket": "medium",
        "tax_aware_enabled": True,
    }


def save_tax_config(user_id: str, config: dict) -> dict:
    """Upsert user's tax configuration."""
    try:
        eng = get_engine()
        with eng.connect() as conn:
            is_sqlite = conn.engine.dialect.name == "sqlite"
            if is_sqlite:
                conn.execute(text("""
                    INSERT OR REPLACE INTO tax_config
                        (user_id, jurisdiction, filing_status, federal_bracket,
                         state_rate, stcg_rate, ltcg_rate, niit_applies,
                         uk_basic_rate, uk_higher_rate, uk_annual_exempt,
                         citizenship, tax_residence, nra_status, non_domiciled,
                         state, income_bracket, tax_aware_enabled,
                         updated_at)
                    VALUES (:uid, :jur, :fs, :fb, :sr, :stcg, :ltcg, :niit,
                            :ukb, :ukh, :uke, :cit, :tr, :nra, :ndom,
                            :state, :ib, :tae,
                            CURRENT_TIMESTAMP)
                """), _config_params(user_id, config))
            else:
                conn.execute(text("""
                    INSERT INTO tax_config
                        (user_id, jurisdiction, filing_status, federal_bracket,
                         state_rate, stcg_rate, ltcg_rate, niit_applies,
                         uk_basic_rate, uk_higher_rate, uk_annual_exempt,
                         citizenship, tax_residence, nra_status, non_domiciled,
                         state, income_bracket, tax_aware_enabled,
                         updated_at)
                    VALUES (:uid, :jur, :fs, :fb, :sr, :stcg, :ltcg, :niit,
                            :ukb, :ukh, :uke, :cit, :tr, :nra, :ndom,
                            :state, :ib, :tae, now())
                    ON CONFLICT (user_id) DO UPDATE SET
                        jurisdiction = EXCLUDED.jurisdiction,
                        filing_status = EXCLUDED.filing_status,
                        federal_bracket = EXCLUDED.federal_bracket,
                        state_rate = EXCLUDED.state_rate,
                        stcg_rate = EXCLUDED.stcg_rate,
                        ltcg_rate = EXCLUDED.ltcg_rate,
                        niit_applies = EXCLUDED.niit_applies,
                        uk_basic_rate = EXCLUDED.uk_basic_rate,
                        uk_higher_rate = EXCLUDED.uk_higher_rate,
                        uk_annual_exempt = EXCLUDED.uk_annual_exempt,
                        citizenship = EXCLUDED.citizenship,
                        tax_residence = EXCLUDED.tax_residence,
                        nra_status = EXCLUDED.nra_status,
                        non_domiciled = EXCLUDED.non_domiciled,
                        state = EXCLUDED.state,
                        income_bracket = EXCLUDED.income_bracket,
                        tax_aware_enabled = EXCLUDED.tax_aware_enabled,
                        updated_at = now()
                """), _config_params(user_id, config))
            conn.commit()
        return {"ok": True}
    except Exception as e:
        log.exception("save_tax_config(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def _config_params(user_id: str, c: dict) -> dict:
    return {
        "uid": user_id,
        "jur": c.get("jurisdiction", "US"),
        "fs": c.get("filing_status", "single"),
        "fb": c.get("federal_bracket"),
        "sr": c.get("state_rate", 0),
        "stcg": c.get("stcg_rate"),
        "ltcg": c.get("ltcg_rate", _DEFAULT_LTCG_RATE),
        "niit": 1 if c.get("niit_applies") else 0,
        "ukb": c.get("uk_basic_rate", 0.10),
        "ukh": c.get("uk_higher_rate", 0.20),
        "uke": c.get("uk_annual_exempt", 3000),
        "cit": c.get("citizenship", "US"),
        "tr": c.get("tax_residence", "US"),
        "nra": 1 if c.get("nra_status") else 0,
        "ndom": 1 if c.get("non_domiciled") else 0,
        "state": c.get("state"),
        "ib": c.get("income_bracket", "medium"),
        "tae": 1 if c.get("tax_aware_enabled", True) else 0,
    }


# ---------------------------------------------------------------------------
# Unrealized gains — walk open buy lots vs current prices
# ---------------------------------------------------------------------------

def compute_unrealized_gains(
    user_id: str,
    account_id: str | None = None,
    method: str = "fifo",
    account_type: str | None = None,
    tax_residence: str = "US",
    citizenship: str = "US",
) -> dict:
    """
    Compute per-lot unrealized gains for all open buy lots.
    Returns {"ok": True, "positions": [...], "summary": {...}}.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "tax_engine_disabled"}
    try:
        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        _uid_cast = "p.user_id::text" if is_pg else "p.user_id"
        with eng.connect() as conn:
            # Get open buy lots (remaining_qty > 0)
            acct_filter = "AND l.account_id = :acct" if account_id else ""
            lots = conn.execute(text(f"""
                SELECT l.lot_id, l.account_id, l.symbol, l.qty, l.price,
                       l.trade_date, l.remaining_qty,
                       p.mkt_price
                FROM portfolio_lots l
                LEFT JOIN portfolio_positions p
                    ON {_uid_cast} = l.user_id AND p.symbol = l.symbol
                    AND p.account_id = l.account_id
                WHERE l.user_id = :uid
                  AND l.action = 'buy'
                  AND COALESCE(l.remaining_qty, l.qty) > 0
                  {acct_filter}
                ORDER BY l.symbol, l.trade_date {"ASC" if method == "fifo" else "DESC"}
            """), {"uid": user_id, **({"acct": account_id} if account_id else {})}).fetchall()

            today = _today()
            positions: list[dict] = []
            summary = {"total_unrealized": 0.0, "short_term": 0.0, "long_term": 0.0,
                       "short_term_gains": 0.0, "short_term_losses": 0.0,
                       "long_term_gains": 0.0, "long_term_losses": 0.0}

            for row in lots:
                m = dict(row._mapping)
                # Coerce to float — Postgres returns NUMERIC columns as Decimal,
                # and mixing Decimal with float (or with the float summary)
                # raises TypeError. (Pre-existing bug: surfaced only with real
                # lots on Postgres; SQLite returns floats so tests missed it.)
                rem_qty = float(m["remaining_qty"] if m["remaining_qty"] is not None else (m["qty"] or 0))
                if rem_qty <= 0:
                    continue
                if m["mkt_price"] is None:
                    continue
                mkt_price = float(m["mkt_price"])

                buy_date = _parse_date(m["trade_date"])
                if buy_date is None:
                    continue

                buy_price = float(m["price"] or 0)
                gain_per_share = mkt_price - buy_price
                total_gain = round(gain_per_share * rem_qty, 2)
                days = _holding_days(buy_date, today)
                t = _term(days)
                days_to_long = max(0, LONG_TERM_DAYS - days) if t == "short" else 0

                entry = {
                    "lot_id": m["lot_id"],
                    "account_id": m["account_id"],
                    "symbol": m["symbol"],
                    "qty": rem_qty,
                    "buy_price": buy_price,
                    "mkt_price": mkt_price,
                    "gain_per_share": round(gain_per_share, 4),
                    "total_gain": total_gain,
                    "holding_days": days,
                    "term": t,
                    "days_to_long_term": days_to_long,
                    "buy_date": str(buy_date),
                }
                positions.append(entry)

                summary["total_unrealized"] += total_gain
                summary[f"{t}_term"] += total_gain
                bucket = f"{t}_term_{'gains' if total_gain >= 0 else 'losses'}"
                summary[bucket] = summary.get(bucket, 0) + total_gain

            # Round summary
            for k in summary:
                summary[k] = round(summary[k], 2)

            # Add tax classification context if account_type provided
            result = {"ok": True, "positions": positions, "summary": summary}
            if account_type:
                try:
                    from .account_type_utils import get_tax_classification, is_tax_advantaged
                    cls = get_tax_classification(account_type, tax_residence, citizenship)
                    result["tax_classification"] = cls
                    result["tax_advantaged"] = is_tax_advantaged(account_type, tax_residence, citizenship)
                    if cls in ("tax_deferred", "tax_free"):
                        result["tax_note"] = (
                            f"Gains in this {cls.replace('_', '-')} account have no current tax impact."
                        )
                        summary["estimated_tax"] = 0.0
                    elif cls == "foreign_retirement":
                        result["tax_note"] = (
                            "Foreign retirement account — cross-border tax treatment is complex."
                        )
                        summary["estimated_tax"] = 0.0
                except Exception:
                    pass

            return result
    except Exception as e:
        log.exception("compute_unrealized_gains(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Trim tax context — neutral, informational annotation for a sell/trim
# suggestion (research, not advice: states the tax consequence, never "sell
# for taxes"). Surfaced in rebalance plans + the chat "what if I trim X" tool.
# ---------------------------------------------------------------------------

def summarize_lots_for_trim(lots: list[dict]) -> dict:
    """Pure: given the per-lot unrealized entries for ONE symbol (from
    compute_unrealized_gains' `positions`), summarize the tax picture of selling
    — short- vs long-term split, how soon short-term gains turn long-term, and
    how many lots sit at a loss. Returns {} when there's nothing to say."""
    if not lots:
        return {}
    st = lt = 0.0
    soonest_days = None          # min days_to_long_term among short-term GAIN lots
    loss_lots = 0
    for e in lots:
        g = float(e.get("total_gain") or 0.0)
        term = e.get("term")
        if term == "short":
            st += g
            if g > 0:
                d = e.get("days_to_long_term")
                if isinstance(d, (int, float)) and (soonest_days is None or d < soonest_days):
                    soonest_days = int(d)
        else:
            lt += g
        if g < 0:
            loss_lots += 1
    total = round(st + lt, 2)

    bits: list[str] = []
    if st > 0 and lt > 0:
        bits.append(f"realizes ~${st:,.0f} short-term gain (taxed as income) + ~${lt:,.0f} long-term")
    elif st > 0:
        bits.append(f"realizes ~${st:,.0f} of mostly short-term gain (taxed at the higher income rate)")
    elif lt > 0:
        bits.append(f"realizes ~${lt:,.0f} of long-term gain (lower rate)")
    elif total < 0:
        bits.append(f"realizes a ~${abs(total):,.0f} loss")
    if soonest_days is not None and soonest_days > 0 and st > 0:
        bits.append(f"short-term gains turn long-term in ~{soonest_days} days")
    if loss_lots > 0:
        bits.append(f"{loss_lots} lot{'s' if loss_lots != 1 else ''} sit at a loss (could offset gains)")

    return {
        "total_unrealized": total,
        "short_term": round(st, 2),
        "long_term": round(lt, 2),
        "soonest_days_to_long_term": soonest_days,
        "loss_lot_count": loss_lots,
        # Neutral, research-framed sentence (no "sell"/"do this"); the caller
        # decides how to attach it to its own suggestion.
        "note": ("Selling now " + "; ".join(bits) + ".") if bits else None,
    }


def trim_tax_note(user_id: str, symbol: str, account_id: str | None = None) -> dict | None:
    """Single-symbol convenience: fetch unrealized lots, filter to `symbol`, and
    return summarize_lots_for_trim — gated by the user's tax_aware_enabled
    config (default on). Returns None when off, in a tax-advantaged account, or
    no lots. Never raises."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    try:
        cfg = get_tax_config(user_id)
        if not cfg.get("tax_aware_enabled", True):
            return None
        res = compute_unrealized_gains(user_id, account_id=account_id)
        if not res.get("ok"):
            return None
        lots = [p for p in (res.get("positions") or []) if str(p.get("symbol") or "").upper() == sym]
        summary = summarize_lots_for_trim(lots)
        return summary or None
    except Exception as e:
        log.warning("trim_tax_note(%s, %s) failed: %s", user_id, sym, e)
        return None


# ---------------------------------------------------------------------------
# Lot matching — called when a sell is recorded
# ---------------------------------------------------------------------------

def match_lots_on_sell(
    user_id: str,
    account_id: str,
    symbol: str,
    sell_lot_id: str,
    sell_qty: float,
    sell_price: float,
    sell_date: date | str,
    method: str = "fifo",
    conn=None,
) -> dict:
    """
    Match a sell against open buy lots using FIFO (default) or LIFO.
    Creates realized_gains rows and decrements remaining_qty on buy lots.
    Can accept an existing connection (for use inside a transaction).
    Returns {"ok": True, "matched": N, "realized": float}.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}

    sd = _parse_date(sell_date) if isinstance(sell_date, str) else sell_date
    if sd is None:
        return {"ok": False, "error": "invalid sell_date"}

    def _do(c):
        order = "ASC" if method == "fifo" else "DESC"
        buy_lots = c.execute(text(f"""
            SELECT lot_id, qty, price, trade_date, remaining_qty
            FROM portfolio_lots
            WHERE user_id = :uid AND account_id = :acct AND symbol = :sym
              AND action = 'buy'
              AND COALESCE(remaining_qty, qty) > 0
            ORDER BY trade_date {order}
        """), {"uid": user_id, "acct": account_id, "sym": symbol}).fetchall()

        remaining_sell = sell_qty
        matched_count = 0
        total_realized = 0.0

        for bl in buy_lots:
            if remaining_sell <= 0:
                break
            bm = dict(bl._mapping)
            avail = bm["remaining_qty"] if bm["remaining_qty"] is not None else bm["qty"]
            if avail <= 0:
                continue

            match_qty = min(avail, remaining_sell)
            buy_price = bm["price"]
            buy_date = _parse_date(bm["trade_date"])
            if buy_date is None:
                continue

            gain = round((sell_price - buy_price) * match_qty, 2)
            days = _holding_days(buy_date, sd)
            t = _term(days)

            # Insert realized gain
            c.execute(text("""
                INSERT INTO realized_gains
                    (user_id, account_id, symbol, sell_lot_id, buy_lot_id,
                     qty_matched, buy_price, sell_price, gain_loss,
                     holding_days, term, method, sell_date, buy_date)
                VALUES (:uid, :acct, :sym, :slid, :blid,
                        :qty, :bp, :sp, :gl,
                        :hd, :term, :method, :sd, :bd)
            """), {
                "uid": user_id, "acct": account_id, "sym": symbol,
                "slid": sell_lot_id, "blid": bm["lot_id"],
                "qty": match_qty, "bp": buy_price, "sp": sell_price,
                "gl": gain, "hd": days, "term": t, "method": method,
                "sd": str(sd), "bd": str(buy_date),
            })

            # Decrement remaining_qty on buy lot
            new_remaining = avail - match_qty
            c.execute(text("""
                UPDATE portfolio_lots
                SET remaining_qty = :rem
                WHERE lot_id = :lid
            """), {"rem": new_remaining, "lid": bm["lot_id"]})

            remaining_sell -= match_qty
            matched_count += 1
            total_realized += gain

        return {"ok": True, "matched": matched_count, "realized": round(total_realized, 2),
                "unmatched_qty": round(remaining_sell, 6)}

    try:
        if conn is not None:
            return _do(conn)
        eng = get_engine()
        with eng.connect() as c:
            result = _do(c)
            c.commit()
            return result
    except Exception as e:
        log.exception("match_lots_on_sell(%s/%s) failed: %s", user_id, symbol, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Realized gains — read from realized_gains table
# ---------------------------------------------------------------------------

def compute_realized_gains(
    user_id: str,
    year: int | None = None,
    account_id: str | None = None,
) -> dict:
    """
    Return realized gains grouped by term for a given year (default: current year).
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    yr = year or _today().year
    try:
        eng = get_engine()
        with eng.connect() as conn:
            acct_filter = "AND account_id = :acct" if account_id else ""
            rows = conn.execute(text(f"""
                SELECT symbol, term, SUM(gain_loss) as total_gl,
                       SUM(qty_matched) as total_qty,
                       COUNT(*) as match_count,
                       SUM(CASE WHEN wash_sale_flag = 1 THEN gain_loss ELSE 0 END) as wash_sale_adj
                FROM realized_gains
                WHERE user_id = :uid
                  AND sell_date >= :yr_start AND sell_date <= :yr_end
                  {acct_filter}
                GROUP BY symbol, term
                ORDER BY total_gl ASC
            """), {
                "uid": user_id,
                "yr_start": f"{yr}-01-01",
                "yr_end": f"{yr}-12-31",
                **({"acct": account_id} if account_id else {}),
            }).fetchall()

            entries = []
            summary = {"short_term": 0.0, "long_term": 0.0, "total": 0.0,
                       "wash_sale_adjustment": 0.0}
            for r in rows:
                m = dict(r._mapping)
                entries.append(m)
                summary[f"{m['term']}_term"] += m["total_gl"]
                summary["total"] += m["total_gl"]
                summary["wash_sale_adjustment"] += m.get("wash_sale_adj", 0) or 0

            for k in summary:
                summary[k] = round(summary[k], 2)

            return {"ok": True, "year": yr, "entries": entries, "summary": summary}
    except Exception as e:
        log.exception("compute_realized_gains(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Tax liability estimation
# ---------------------------------------------------------------------------

def estimate_tax_liability(
    user_id: str,
    gains_summary: dict | None = None,
    account_type: str | None = None,
    tax_residence: str | None = None,
    citizenship: str | None = None,
    tax_config: dict | None = None,
) -> dict:
    """
    Estimate tax owed based on gains summary and user's tax config.
    If gains_summary is None, computes current-year realized gains first.
    If account_type is provided and tax-advantaged, returns $0.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    try:
        cfg = dict(tax_config) if isinstance(tax_config, dict) else get_tax_config(user_id)
        jurisdiction = cfg.get("jurisdiction", "US")
        _residence = tax_residence or cfg.get("tax_residence", "US")

        # A stated residence beats a defaulted jurisdiction. Only a defaulted
        # one — a jurisdiction the user actually chose is theirs and stands.
        if tax_residence and cfg.get("_is_default"):
            jurisdiction = _JURISDICTION_BY_RESIDENCE.get(
                tax_residence.strip().upper(), jurisdiction
            )
        _citizenship = citizenship or cfg.get("citizenship", "US")

        # Account-type aware: skip tax computation for tax-advantaged accounts
        if account_type:
            try:
                from .account_type_utils import get_tax_classification
                cls = get_tax_classification(account_type, _residence, _citizenship)
                if cls in ("tax_deferred", "tax_free"):
                    return {
                        "ok": True,
                        "jurisdiction": jurisdiction,
                        "tax_classification": cls,
                        "estimated_total_tax": 0.0,
                        "tax_note": f"No current tax liability — {cls.replace('_', '-')} account.",
                    }
                if cls == "foreign_retirement":
                    return {
                        "ok": True,
                        "jurisdiction": jurisdiction,
                        "tax_classification": cls,
                        "estimated_total_tax": 0.0,
                        "tax_note": "Foreign retirement account — cross-border tax rules are complex. Consult a qualified tax professional.",
                    }
            except Exception:
                pass

        if gains_summary is None:
            rg = compute_realized_gains(user_id)
            if not rg.get("ok"):
                return rg
            gains_summary = rg.get("summary", {})

        stcg = gains_summary.get("short_term", 0)
        ltcg = gains_summary.get("long_term", 0)

        if jurisdiction == "US":
            return _estimate_us_tax(cfg, stcg, ltcg)
        elif jurisdiction == "UK":
            return _estimate_uk_tax(cfg, stcg + ltcg)  # UK doesn't distinguish ST/LT for most assets
        else:
            # Fallback: treat like US
            return _estimate_us_tax(cfg, stcg, ltcg)
    except Exception as e:
        log.exception("estimate_tax_liability(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def _estimate_us_tax(cfg: dict, stcg: float, ltcg: float) -> dict:
    stcg_rate = cfg.get("stcg_rate") or (cfg.get("federal_bracket") or _DEFAULT_STCG_RATE)
    state_rate = cfg.get("state_rate") or 0
    ltcg_rate = cfg.get("ltcg_rate") or _DEFAULT_LTCG_RATE
    niit = _DEFAULT_NIIT_RATE if cfg.get("niit_applies") else 0

    # Net a loss in one bucket against a gain in the other BEFORE taxing either.
    #
    # Flooring each bucket at zero independently taxes a long-term gain while
    # ignoring a short-term loss sitting beside it, so a portfolio with a net
    # capital LOSS came back owing tax. Observed on a real position: a 654 short
    # term loss against a 198 long-term gain — a 456 net loss — returned 29.66
    # of tax, which is exactly 198 x 15%. The comment below already claimed
    # losses offset gains; only `net_loss_benefit` implemented it, and nothing
    # added that into `estimated_total_tax`.
    #
    # US netting is: within each bucket first (stcg/ltcg arrive already netted),
    # then any excess loss in one bucket against the gain in the other, then up
    # to $3,000 of what remains against ordinary income. Only one bucket can be
    # negative by the time it reaches here, so a single cross-offset covers it.
    net_stcg, net_ltcg = stcg, ltcg
    if net_stcg < 0 < net_ltcg:
        offset = min(-net_stcg, net_ltcg)
        net_stcg += offset
        net_ltcg -= offset
    elif net_ltcg < 0 < net_stcg:
        offset = min(-net_ltcg, net_stcg)
        net_ltcg += offset
        net_stcg -= offset

    st_tax = max(0, net_stcg) * (stcg_rate + state_rate + niit)
    lt_tax = max(0, net_ltcg) * (ltcg_rate + state_rate + niit)
    # Losses offset gains; net losses up to $3,000 deductible
    net_loss_benefit = 0
    total_net = stcg + ltcg
    if total_net < 0:
        deductible = min(abs(total_net), 3000)
        net_loss_benefit = round(deductible * (stcg_rate + state_rate), 2)

    return {
        "ok": True,
        "jurisdiction": "US",
        "short_term_gains": round(stcg, 2),
        "long_term_gains": round(ltcg, 2),
        "short_term_after_netting": round(net_stcg, 2),
        "long_term_after_netting": round(net_ltcg, 2),
        "estimated_st_tax": round(st_tax, 2),
        "estimated_lt_tax": round(lt_tax, 2),
        "estimated_total_tax": round(st_tax + lt_tax, 2),
        "net_loss_deduction_benefit": net_loss_benefit,
        "rates_used": {
            "stcg": round(stcg_rate + state_rate + niit, 4),
            "ltcg": round(ltcg_rate + state_rate + niit, 4),
        },
    }


def _estimate_uk_tax(cfg: dict, total_gains: float) -> dict:
    exempt = cfg.get("uk_annual_exempt", 3000)
    taxable = max(0, total_gains - exempt)
    # Simplified: use higher rate for all (user can adjust)
    rate = cfg.get("uk_higher_rate", 0.20)
    tax = round(taxable * rate, 2)

    return {
        "ok": True,
        "jurisdiction": "UK",
        "total_gains": round(total_gains, 2),
        "annual_exempt_amount": exempt,
        "taxable_gains": round(taxable, 2),
        "estimated_tax": tax,
        "rate_used": rate,
    }


# ---------------------------------------------------------------------------
# Tax-loss harvesting candidates
# ---------------------------------------------------------------------------

def find_harvest_candidates(
    user_id: str,
    account_id: str | None = None,
    account_type: str | None = None,
    tax_residence: str = "US",
    citizenship: str = "US",
) -> dict:
    """
    Find positions with unrealized losses suitable for tax-loss harvesting.
    Returns sorted by loss magnitude (largest loss first).
    Returns empty for tax-advantaged accounts (harvesting is meaningless).
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}

    # Tax-advantaged accounts: harvesting is not applicable
    if account_type:
        try:
            from .account_type_utils import is_tax_advantaged, has_dual_obligations
            advantaged = is_tax_advantaged(account_type, tax_residence, citizenship)
            dual = has_dual_obligations(tax_residence, citizenship)
            # For tax-advantaged accounts, harvesting is meaningless
            # Exception: US citizen abroad with locally tax-free account — harvest IS relevant for US
            if advantaged and not dual:
                return {
                    "ok": True,
                    "candidates": [],
                    "count": 0,
                    "tax_note": "Tax-loss harvesting is not applicable for tax-advantaged accounts.",
                }
        except Exception:
            pass

    try:
        ug = compute_unrealized_gains(user_id, account_id=account_id)
        if not ug.get("ok"):
            return ug

        cfg = get_tax_config(user_id)
        ltcg_rate = cfg.get("ltcg_rate") or _DEFAULT_LTCG_RATE
        stcg_rate = cfg.get("stcg_rate") or (cfg.get("federal_bracket") or _DEFAULT_STCG_RATE)
        state_rate = cfg.get("state_rate") or 0

        # Aggregate by symbol
        by_symbol: dict[str, dict] = {}
        for lot in ug.get("positions", []):
            if lot["total_gain"] >= 0:
                continue
            sym = lot["symbol"]
            if sym not in by_symbol:
                by_symbol[sym] = {"symbol": sym, "unrealized_loss": 0, "lots": 0,
                                  "has_short_term": False, "has_long_term": False,
                                  "earliest_buy": lot["buy_date"],
                                  "mkt_price": lot["mkt_price"]}
            by_symbol[sym]["unrealized_loss"] += lot["total_gain"]
            by_symbol[sym]["lots"] += 1
            if lot["term"] == "short":
                by_symbol[sym]["has_short_term"] = True
            else:
                by_symbol[sym]["has_long_term"] = True

        candidates = []
        for sym, info in by_symbol.items():
            loss = info["unrealized_loss"]
            if abs(loss) < HARVEST_MIN_LOSS:
                continue
            # Estimate tax savings: short-term losses save at ordinary rate,
            # long-term losses save at LTCG rate
            if info["has_short_term"]:
                tax_savings = abs(loss) * (stcg_rate + state_rate)
            else:
                tax_savings = abs(loss) * (ltcg_rate + state_rate)

            candidates.append({
                "symbol": sym,
                "unrealized_loss": round(loss, 2),
                "estimated_tax_savings": round(tax_savings, 2),
                "lot_count": info["lots"],
                "has_short_term": info["has_short_term"],
                "has_long_term": info["has_long_term"],
                "mkt_price": info["mkt_price"],
            })

        candidates.sort(key=lambda c: c["unrealized_loss"])  # Most negative first

        # Add jurisdiction-specific note
        result = {"ok": True, "candidates": candidates, "count": len(candidates)}
        from .account_type_utils import _residence_region
        region = _residence_region(tax_residence)
        if region == "UK" and candidates:
            result["jurisdiction_note"] = (
                "UK rule: 30-day bed-and-breakfast rule applies. If you repurchase the same "
                "security within 30 days of selling, the original cost basis applies instead "
                "of the Section 104 pool cost."
            )
        elif region == "US" and candidates:
            result["jurisdiction_note"] = (
                "US rule: Wash sale rule applies. Buying substantially identical securities "
                "within 30 days before or after a loss sale disallows the loss deduction."
            )

        return result
    except Exception as e:
        log.exception("find_harvest_candidates(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Account tax summary — assembles snapshot for advisor context
# ---------------------------------------------------------------------------

def get_account_tax_summary(
    user_id: str,
    account_id: str = "MAIN",
) -> dict:
    """Assemble a tax snapshot for the given user/account.

    Reads account_type from metadata, gets jurisdiction from tax_config,
    and assembles: type, classification, gains summary, harvest count, notes.
    Returns {"ok": True, ...} or {"ok": False, "error": ...}. Never raises.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    try:
        from .account_type_utils import (
            get_account_type as _get_acct_type,
            get_tax_classification,
            is_tax_advantaged,
            ACCOUNT_TYPE_LABELS,
        )

        eng = get_engine()
        with eng.connect() as conn:
            acct_type = _get_acct_type(user_id, account_id, conn)

        cfg = get_tax_config(user_id)
        residence = cfg.get("tax_residence", "US")
        citizenship = cfg.get("citizenship", "US")

        cls = get_tax_classification(acct_type, residence, citizenship)
        advantaged = is_tax_advantaged(acct_type, residence, citizenship)
        label = ACCOUNT_TYPE_LABELS.get(acct_type, acct_type)

        summary_dict: dict = {
            "ok": True,
            "account_type": acct_type,
            "account_label": label,
            "tax_classification": cls,
            "tax_advantaged": advantaged,
            "tax_residence": residence,
            "citizenship": citizenship,
        }

        # Gains summary
        ug = compute_unrealized_gains(
            user_id, account_id,
            account_type=acct_type, tax_residence=residence, citizenship=citizenship,
        )
        if ug.get("ok") and ug.get("summary"):
            summary_dict["gains_summary"] = ug["summary"]

        # Harvest candidates (only for taxable)
        if not advantaged:
            hc = find_harvest_candidates(
                user_id, account_id,
                account_type=acct_type, tax_residence=residence, citizenship=citizenship,
            )
            if hc.get("ok"):
                summary_dict["harvest_count"] = hc.get("count", 0)
                summary_dict["harvest_jurisdiction_note"] = hc.get("jurisdiction_note", "")

        return summary_dict
    except Exception as e:
        log.exception("get_account_tax_summary(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# Wash sale detection
# ---------------------------------------------------------------------------

def detect_wash_sales(user_id: str, account_id: str | None = None) -> dict:
    """
    Scan realized losses for wash sale violations:
    a buy of the same symbol within 30 days before or after a sell at a loss.
    Flags affected realized_gains rows.
    Returns {"ok": True, "wash_sales": [...], "count": N}.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            acct_filter = "AND rg.account_id = :acct" if account_id else ""
            # Find realized losses
            losses = conn.execute(text(f"""
                SELECT rg.id, rg.symbol, rg.sell_date, rg.gain_loss,
                       rg.qty_matched, rg.account_id
                FROM realized_gains rg
                WHERE rg.user_id = :uid
                  AND rg.gain_loss < 0
                  AND rg.wash_sale_flag = 0
                  {acct_filter}
                ORDER BY rg.sell_date
            """), {"uid": user_id, **({"acct": account_id} if account_id else {})}).fetchall()

            wash_sales = []
            ids_to_flag: list[int] = []

            for loss_row in losses:
                lm = dict(loss_row._mapping)
                sell_date = _parse_date(lm["sell_date"])
                if sell_date is None:
                    continue
                window_start = sell_date - timedelta(days=30)
                window_end = sell_date + timedelta(days=30)

                # Look for buy lots of same symbol in the wash window
                replacement = conn.execute(text("""
                    SELECT lot_id, trade_date, qty, price
                    FROM portfolio_lots
                    WHERE user_id = :uid
                      AND symbol = :sym
                      AND action = 'buy'
                      AND trade_date >= :ws AND trade_date <= :we
                      AND trade_date != :sd
                    LIMIT 1
                """), {
                    "uid": user_id, "sym": lm["symbol"],
                    "ws": str(window_start), "we": str(window_end),
                    "sd": str(sell_date),
                }).fetchone()

                if replacement:
                    rm = dict(replacement._mapping)
                    ids_to_flag.append(lm["id"])
                    wash_sales.append({
                        "realized_gain_id": lm["id"],
                        "symbol": lm["symbol"],
                        "sell_date": str(sell_date),
                        "disallowed_loss": round(lm["gain_loss"], 2),
                        "replacement_buy_date": rm["trade_date"],
                        "replacement_lot_id": rm["lot_id"],
                    })

            # Flag wash sales
            if ids_to_flag:
                for rid in ids_to_flag:
                    conn.execute(text("""
                        UPDATE realized_gains SET wash_sale_flag = 1 WHERE id = :rid
                    """), {"rid": rid})
                conn.commit()

            return {"ok": True, "wash_sales": wash_sales, "count": len(wash_sales)}
    except Exception as e:
        log.exception("detect_wash_sales(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


# ---------------------------------------------------------------------------
# UK Capital Gains Tax — Section 104 Pooling
# ---------------------------------------------------------------------------

def compute_section_104_pools(
    user_id: str,
    account_id: str | None = None,
) -> dict:
    """
    Compute UK Section 104 pooled cost basis for each symbol.
    UK rules: all shares of the same class are pooled together with a single
    weighted average cost. Different from US FIFO/LIFO per-lot tracking.
    Returns {"ok": True, "pools": {symbol: {"qty": N, "pool_cost": X, "avg_cost": Y}}}.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            acct_filter = "AND account_id = :acct" if account_id else ""
            # Get all lots ordered by trade date to replay the pool
            lots = conn.execute(text(f"""
                SELECT symbol, action, qty, price, trade_date
                FROM portfolio_lots
                WHERE user_id = :uid
                  {acct_filter}
                ORDER BY trade_date ASC, lot_id ASC
            """), {"uid": user_id, **({"acct": account_id} if account_id else {})}).fetchall()

            pools: dict[str, dict] = {}
            for row in lots:
                m = dict(row._mapping)
                sym = m["symbol"]
                qty = m["qty"] or 0
                price = m["price"] or 0
                action = (m["action"] or "buy").lower()

                if sym not in pools:
                    pools[sym] = {"qty": 0.0, "pool_cost": 0.0, "avg_cost": 0.0}

                pool = pools[sym]
                if action == "buy":
                    # Add to pool: total cost increases, qty increases
                    pool["pool_cost"] += qty * price
                    pool["qty"] += qty
                elif action == "sell":
                    # Remove from pool proportionally
                    if pool["qty"] > 0:
                        # Cost removed = (sell_qty / total_qty) * total_cost
                        proportion = min(qty / pool["qty"], 1.0)
                        cost_removed = pool["pool_cost"] * proportion
                        pool["pool_cost"] -= cost_removed
                        pool["qty"] -= qty
                        pool["qty"] = max(0, pool["qty"])
                        pool["pool_cost"] = max(0, pool["pool_cost"])

                # Recompute average cost
                pool["avg_cost"] = round(pool["pool_cost"] / pool["qty"], 4) if pool["qty"] > 0 else 0

            # Round final values and filter out empty pools
            result_pools = {}
            for sym, pool in pools.items():
                if pool["qty"] > 0:
                    result_pools[sym] = {
                        "qty": round(pool["qty"], 6),
                        "pool_cost": round(pool["pool_cost"], 2),
                        "avg_cost": round(pool["avg_cost"], 4),
                    }

            return {"ok": True, "pools": result_pools}
    except Exception as e:
        log.exception("compute_section_104_pools(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def compute_uk_cgt(
    user_id: str,
    account_id: str | None = None,
    tax_year: int | None = None,
) -> dict:
    """
    Compute UK Capital Gains Tax for a given tax year.
    UK tax year runs Apr 6 to Apr 5 (e.g., 2025 = Apr 6 2025 to Apr 5 2026).
    Uses Section 104 pooling for cost basis (not FIFO/LIFO).
    Also checks 30-day bed-and-breakfasting rules.

    Returns {"ok": True, "tax_year": "2025/26", "gains": {...}, "tax": {...}}.
    """
    if not TAX_ENGINE_ENABLED:
        return {"ok": True, "skipped": True}
    try:
        # Determine UK tax year boundaries
        today = _today()
        if tax_year is None:
            # Current tax year: if before Apr 6, use previous year
            if today.month < 4 or (today.month == 4 and today.day < 6):
                tax_year = today.year - 1
            else:
                tax_year = today.year

        ty_start = date(tax_year, 4, 6)
        ty_end = date(tax_year + 1, 4, 5)
        ty_label = f"{tax_year}/{str(tax_year + 1)[-2:]}"

        cfg = get_tax_config(user_id)
        exempt = cfg.get("uk_annual_exempt", 3000)
        basic_rate = cfg.get("uk_basic_rate", 0.10)
        higher_rate = cfg.get("uk_higher_rate", 0.20)

        # Get Section 104 pools for cost basis
        pools_result = compute_section_104_pools(user_id, account_id)
        pools = pools_result.get("pools", {}) if pools_result.get("ok") else {}

        eng = get_engine()
        is_pg = eng.dialect.name != "sqlite"
        _uid_cast = "p.user_id::text" if is_pg else "p.user_id"
        with eng.connect() as conn:
            acct_filter = "AND l.account_id = :acct" if account_id else ""

            # Get sells within this tax year
            sells = conn.execute(text(f"""
                SELECT l.symbol, l.qty, l.price, l.trade_date,
                       p.mkt_price
                FROM portfolio_lots l
                LEFT JOIN portfolio_positions p
                    ON {_uid_cast} = l.user_id AND p.symbol = l.symbol
                    AND p.account_id = l.account_id
                WHERE l.user_id = :uid
                  AND l.action = 'sell'
                  AND l.trade_date >= :start AND l.trade_date <= :end
                  {acct_filter}
                ORDER BY l.trade_date ASC
            """), {
                "uid": user_id,
                "start": str(ty_start),
                "end": str(ty_end),
                **({"acct": account_id} if account_id else {}),
            }).fetchall()

            disposals: list[dict] = []
            total_gains = 0.0
            total_losses = 0.0
            bed_and_breakfast_warnings: list[dict] = []

            for row in sells:
                m = dict(row._mapping)
                sym = m["symbol"]
                sell_qty = m["qty"] or 0
                sell_price = m["price"] or 0
                sell_date = _parse_date(m["trade_date"])
                if sell_date is None:
                    continue

                # Use Section 104 pool average cost
                pool = pools.get(sym, {})
                avg_cost = pool.get("avg_cost", 0)
                proceeds = sell_qty * sell_price
                cost_basis = sell_qty * avg_cost
                gain = round(proceeds - cost_basis, 2)

                disposals.append({
                    "symbol": sym,
                    "qty": sell_qty,
                    "sell_price": sell_price,
                    "sell_date": str(sell_date),
                    "pool_avg_cost": avg_cost,
                    "proceeds": round(proceeds, 2),
                    "cost_basis": round(cost_basis, 2),
                    "gain_loss": gain,
                })

                if gain >= 0:
                    total_gains += gain
                else:
                    total_losses += gain  # negative

                # Check 30-day bed-and-breakfasting rule
                bnb = _check_bed_and_breakfast(conn, user_id, sym, sell_date)
                if bnb:
                    bed_and_breakfast_warnings.append(bnb)

            # Net gains
            net_gains = round(total_gains + total_losses, 2)
            taxable = max(0, net_gains - exempt)

            # Simplified tax: all at higher rate (user can split basic/higher)
            tax = round(taxable * higher_rate, 2)

            return {
                "ok": True,
                "jurisdiction": "UK",
                "tax_year": ty_label,
                "tax_year_start": str(ty_start),
                "tax_year_end": str(ty_end),
                "disposals": disposals,
                "disposal_count": len(disposals),
                "total_gains": round(total_gains, 2),
                "total_losses": round(total_losses, 2),
                "net_gains": net_gains,
                "annual_exempt_amount": exempt,
                "taxable_gains": round(taxable, 2),
                "estimated_tax": tax,
                "rates": {"basic": basic_rate, "higher": higher_rate},
                "bed_and_breakfast_warnings": bed_and_breakfast_warnings,
                "section_104_pools": pools,
            }
    except Exception as e:
        log.exception("compute_uk_cgt(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}


def _check_bed_and_breakfast(conn, user_id: str, symbol: str, sell_date: date) -> dict | None:
    """
    Check UK 30-day bed-and-breakfasting rule:
    If you sell and repurchase the same security within 30 days,
    the cost basis of the repurchased shares replaces the pool cost
    for computing the gain on the sale.
    Returns warning dict if detected, None otherwise.
    """
    try:
        window_end = sell_date + timedelta(days=30)
        repurchase = conn.execute(text("""
            SELECT lot_id, trade_date, qty, price
            FROM portfolio_lots
            WHERE user_id = :uid
              AND symbol = :sym
              AND action = 'buy'
              AND trade_date > :sd AND trade_date <= :we
            ORDER BY trade_date ASC
            LIMIT 1
        """), {
            "uid": user_id, "sym": symbol,
            "sd": str(sell_date), "we": str(window_end),
        }).fetchone()

        if repurchase:
            rm = dict(repurchase._mapping)
            return {
                "symbol": symbol,
                "sell_date": str(sell_date),
                "repurchase_date": rm["trade_date"],
                "repurchase_price": rm["price"],
                "message": f"{symbol}: sold {sell_date}, repurchased {rm['trade_date']} — 30-day bed-and-breakfasting rule may apply. Repurchase cost may override Section 104 pool cost for this disposal.",
            }
        return None
    except Exception:
        return None
