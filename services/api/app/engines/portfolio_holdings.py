"""Canonical current portfolio holdings.

`portfolio_positions.mkt_value` is an ingest-time field. Demo sessions and CSV
imports can leave it stale while `market_price_daily` has a fresh close. Product
surfaces that say "what you own" should all resolve value the same way:

    latest market close -> stored market price -> stored value/quantity -> cost

The helper aggregates by symbol so downstream screens cannot drift merely
because one path read the stored value and another recomputed it.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import text


def current_holdings_by_symbol(
    conn,
    user_id: str,
    *,
    account_id: str | None = None,
    region: str = "us",
    include_null_user: bool = False,
) -> list[dict[str, Any]]:
    uid = (user_id or "").strip()
    if not uid:
        return []

    where = ["pp.symbol IS NOT NULL", "COALESCE(pp.qty, 0) <> 0"]
    params: dict[str, Any] = {"uid": uid, "region": (region or "us").lower()}
    if include_null_user:
        where.append("(pp.user_id = :uid OR pp.user_id IS NULL)")
    else:
        where.append("pp.user_id = :uid")
    if account_id:
        where.append("pp.account_id = :account_id")
        params["account_id"] = account_id

    rows = conn.execute(text(f"""
        WITH held_symbols AS (
            SELECT DISTINCT UPPER(TRIM(pp.symbol)) AS symbol
            FROM portfolio_positions pp
            WHERE {" AND ".join(where)}
        ),
        latest_price AS (
            SELECT p.symbol, p.close
            FROM market_price_daily p
            JOIN (
                SELECT prices.symbol, MAX(prices.ts) AS max_ts
                FROM market_price_daily prices
                JOIN held_symbols held ON UPPER(prices.symbol) = held.symbol
                WHERE prices.region = :region
                GROUP BY prices.symbol
            ) latest ON latest.symbol = p.symbol AND latest.max_ts = p.ts
            WHERE p.region = :region
        ),
        normalized AS (
            SELECT
                UPPER(TRIM(pp.symbol)) AS symbol,
                COALESCE(pp.qty, 0.0) AS qty,
                pp.avg_cost AS avg_cost,
                pp.currency AS currency,
                COALESCE(
                    NULLIF(lp.close, 0.0),
                    NULLIF(pp.mkt_price, 0.0),
                    CASE
                        WHEN COALESCE(pp.qty, 0.0) <> 0 AND NULLIF(pp.mkt_value, 0.0) IS NOT NULL
                        THEN pp.mkt_value / pp.qty
                        ELSE NULL
                    END,
                    NULLIF(pp.avg_cost, 0.0),
                    0.0
                ) AS current_price,
                pp.exchange_suffix AS exchange_suffix,
                pp.local_currency AS local_currency
            FROM portfolio_positions pp
            LEFT JOIN latest_price lp ON UPPER(lp.symbol) = UPPER(pp.symbol)
            WHERE {" AND ".join(where)}
        )
        SELECT
            symbol,
            SUM(qty) AS qty,
            SUM(qty * current_price) AS mkt_value,
            CASE WHEN SUM(qty) <> 0 THEN SUM(qty * current_price) / SUM(qty) ELSE NULL END AS mkt_price,
            SUM(CASE WHEN avg_cost IS NOT NULL THEN qty * avg_cost ELSE 0 END) AS cost,
            MAX(exchange_suffix) AS exchange_suffix,
            MAX(local_currency) AS local_currency,
            MAX(currency) AS currency
        FROM normalized
        WHERE symbol <> ''
        GROUP BY symbol
        ORDER BY SUM(qty * current_price) DESC
    """), params).mappings().all()

    out: list[dict[str, Any]] = []
    for r in rows:
        mv = float(r.get("mkt_value") or 0.0)
        qty = float(r.get("qty") or 0.0)
        cost = float(r.get("cost") or 0.0)
        price = r.get("mkt_price")
        out.append({
            "symbol": str(r.get("symbol") or "").upper(),
            "qty": qty,
            "mkt_value": mv,
            "mkt_price": None if price is None else float(price),
            "cost": cost,
            "avg_cost": (cost / qty) if qty and cost else None,
            "exchange_suffix": r.get("exchange_suffix"),
            "local_currency": r.get("local_currency"),
            "currency": r.get("currency"),
            "unrealized_pnl_pct": ((mv / cost - 1.0) * 100.0) if cost > 0 and mv > 0 else None,
        })
    return out


def current_position_for_symbol(
    conn,
    user_id: str,
    symbol: str,
    *,
    region: str = "us",
) -> dict[str, Any] | None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return None
    holdings = current_holdings_by_symbol(conn, user_id, region=region)
    total = sum(float(h.get("mkt_value") or 0.0) for h in holdings)
    mine = next((h for h in holdings if h.get("symbol") == sym), None)
    if not mine:
        return None
    return {
        "qty": mine.get("qty"),
        "avg_cost": mine.get("avg_cost"),
        "mkt_value": mine.get("mkt_value"),
        "weight_pct": (float(mine.get("mkt_value") or 0.0) / total * 100.0) if total else None,
        "unrealized_pnl_pct": mine.get("unrealized_pnl_pct"),
    }
