"""Read-only audit of the account that will seed the fund.

The audit resolves a user by email, reads the current portfolio snapshot and
available broker/data evidence, and emits a machine-readable report. It does
not sync brokers, mutate positions, or print credentials.

    python scripts/audit_starting_portfolio.py --email contact@example.com
    python scripts/audit_starting_portfolio.py --email contact@example.com --json-out /tmp/start.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


POSITION_COLUMNS = (
    "account_id",
    "symbol",
    "user_id",
    "qty",
    "avg_cost",
    "mkt_price",
    "mkt_value",
    "currency",
    "updated_at",
    "source",
    "purchase_date",
)


def _ensure_env() -> None:
    """Load the local service env before importing settings, which are cached."""
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    candidates = (
        pathlib.Path(__file__).resolve().parents[2] / ".env",
        pathlib.Path(__file__).resolve().parents[3] / ".env",
        pathlib.Path.home() / "Developer/invest-copilot-v1/services/.env",
    )
    for path in candidates:
        if path.exists():
            load_dotenv(path)
            if os.getenv("NEON_CONN_STR"):
                return


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        try:
            result = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def concentration_metrics(rows: list[dict[str, Any]], value_key: str = "marked_value") -> dict[str, Any]:
    """Return concentration metrics over absolute marked exposure."""
    exposures = []
    for row in rows:
        value = _float(row.get(value_key))
        if value is not None and abs(value) > 0:
            exposures.append((row.get("symbol"), abs(value)))
    total = sum(value for _, value in exposures)
    if total <= 0:
        return {
            "gross_marked_value": 0.0,
            "hhi": None,
            "effective_names": None,
            "top_5_weight": None,
            "top_10_weight": None,
        }
    weights = sorted((value / total for _, value in exposures), reverse=True)
    hhi = sum(weight * weight for weight in weights)
    return {
        "gross_marked_value": round(total, 2),
        "hhi": round(hhi, 6),
        "effective_names": round(1.0 / hhi, 2) if hhi > 0 else None,
        "top_5_weight": round(sum(weights[:5]), 6),
        "top_10_weight": round(sum(weights[:10]), 6),
    }


def build_evidence_gaps(
    *,
    positions: list[dict[str, Any]],
    price_marks: dict[str, dict[str, Any]],
    tables: dict[str, bool],
    lots_count: int,
    realized_gains_count: int,
    transaction_tables: list[str],
    sector_coverage: dict[str, Any],
    now: datetime,
    transaction_rows_count: int | None = None,
    latest_position_snapshot: Any = None,
    stale_after_days: int = 5,
) -> list[str]:
    """Return explicit gaps that block high-confidence portfolio decisions."""
    gaps: list[str] = []
    if not tables.get("broker_connections"):
        gaps.append("broker_connection_record_missing")
    if not tables.get("portfolio_lots") or lots_count == 0:
        gaps.append("lot_history_missing_or_empty")
    if not tables.get("realized_gains") or realized_gains_count == 0:
        gaps.append("realized_gain_history_missing_or_empty")
    if not transaction_tables:
        gaps.append("transaction_ledger_table_not_found")
    elif transaction_rows_count == 0:
        gaps.append("transaction_ledger_empty")
    if any(_float(row.get("avg_cost")) is None for row in positions):
        gaps.append("cost_basis_missing_for_one_or_more_positions")
    if any(row.get("purchase_date") is None for row in positions):
        gaps.append("purchase_date_missing_for_one_or_more_positions")

    unpriced = [row.get("symbol") for row in positions if row.get("symbol") not in price_marks and not row.get("stored_mark")]
    if unpriced:
        gaps.append("market_price_missing_for_one_or_more_positions")
    stale = []
    for symbol, mark in price_marks.items():
        mark_dt = _parse_datetime(mark.get("ts"))
        if mark_dt and (now - mark_dt).total_seconds() > stale_after_days * 86400:
            stale.append(symbol)
    if stale:
        gaps.append("market_price_stale_for_one_or_more_positions")
    position_dt = _parse_datetime(latest_position_snapshot)
    if position_dt and (now - position_dt).total_seconds() > stale_after_days * 86400:
        gaps.append("position_snapshot_stale")
    if not sector_coverage.get("available"):
        gaps.append("sector_classification_not_available")
    elif sector_coverage.get("missing_value", 0) > 0:
        gaps.append("sector_classification_incomplete")

    # The snapshot tables do not establish cash, liabilities, tax reserves, or
    # fixed-income exposure. Those need an account-level reconciliation.
    gaps.append("cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot")
    return gaps


def _columns(inspector, table: str) -> set[str]:
    try:
        return {str(column["name"]) for column in inspector.get_columns(table)}
    except Exception:
        return set()


def _query_rows(conn, sql: str, params: dict[str, Any] | None = None, expanding: str | None = None) -> list[dict[str, Any]]:
    from sqlalchemy import bindparam, text

    statement = text(sql)
    if expanding:
        statement = statement.bindparams(bindparam(expanding, expanding=True))
    return [dict(row) for row in conn.execute(statement, params or {}).mappings().all()]


def _latest_price_marks(conn, symbols: list[str], region: str) -> dict[str, dict[str, Any]]:
    if not symbols:
        return {}
    rows = _query_rows(
        conn,
        """
        SELECT UPPER(symbol) AS symbol, ts, close, source
        FROM market_price_daily
        WHERE region = :region AND UPPER(symbol) IN :symbols
        ORDER BY UPPER(symbol), ts DESC
        """,
        {"region": region, "symbols": symbols},
        expanding="symbols",
    )
    marks: dict[str, dict[str, Any]] = {}
    for row in rows:
        marks.setdefault(str(row["symbol"]), row)
    return marks


def _sector_snapshot(conn, symbols: list[str], values: dict[str, float], inspector) -> dict[str, Any]:
    required = {"symbol", "sector", "run_ts"}
    columns = _columns(inspector, "screen_results")
    if not required.issubset(columns) or not symbols:
        return {"available": False, "covered_names": 0, "missing_names": len(symbols), "missing_value": round(sum(values.values()), 2)}

    rows = _query_rows(
        conn,
        """
        SELECT UPPER(symbol) AS symbol, sector, run_ts
        FROM screen_results
        WHERE UPPER(symbol) IN :symbols AND sector IS NOT NULL
        ORDER BY UPPER(symbol), run_ts DESC
        """,
        {"symbols": symbols},
        expanding="symbols",
    )
    latest: dict[str, str] = {}
    for row in rows:
        sector = str(row.get("sector") or "").strip()
        if sector:
            latest.setdefault(str(row["symbol"]), sector)

    breakdown: defaultdict[str, float] = defaultdict(float)
    covered_value = 0.0
    for symbol, value in values.items():
        sector = latest.get(symbol)
        if sector:
            breakdown[sector] += value
            covered_value += value
    total = sum(values.values())
    missing_value = max(total - covered_value, 0.0)
    return {
        "available": True,
        "covered_names": len(set(latest).intersection(values)),
        "missing_names": max(len(values) - len(set(latest).intersection(values)), 0),
        "covered_value": round(covered_value, 2),
        "missing_value": round(missing_value, 2),
        "breakdown": [
            {"sector": sector, "value": round(value, 2), "weight": round(value / total, 6) if total else None}
            for sector, value in sorted(breakdown.items(), key=lambda item: -item[1])
        ],
    }


def audit_starting_portfolio(engine, email: str, *, region: str = "us", now: datetime | None = None) -> dict[str, Any]:
    """Build the account truth report without issuing any write query."""
    from sqlalchemy import inspect

    now = now or datetime.now(timezone.utc)
    region = str(region or "us").strip().lower() or "us"
    inspector = inspect(engine)
    table_names = {
        table: bool(inspector.has_table(table))
        for table in (
            "app_users",
            "broker_connections",
            "portfolio_positions",
            "portfolio_lots",
            "realized_gains",
            "market_price_daily",
            "screen_results",
        )
    }
    if not table_names["app_users"]:
        raise RuntimeError("app_users table not found; run migrations before auditing an account")
    if not table_names["portfolio_positions"]:
        raise RuntimeError("portfolio_positions table not found; run migrations before auditing an account")

    with engine.connect() as conn:
        users = _query_rows(
            conn,
            "SELECT id, email, created_at FROM app_users WHERE LOWER(email) = LOWER(:email) ORDER BY created_at ASC",
            {"email": email.strip()},
        )
        if not users:
            raise RuntimeError(f"No app user found for {email!r}")
        user = users[0]
        user_id = str(user["id"])

        position_columns = _columns(inspector, "portfolio_positions")
        selected = [column for column in POSITION_COLUMNS if column in position_columns]
        if not {"account_id", "symbol", "qty"}.issubset(selected):
            raise RuntimeError("portfolio_positions is missing account_id, symbol, or qty")
        select_list = ", ".join(f"pp.{column}" for column in selected)
        user_clause = "(pp.user_id = :uid OR pp.user_id IS NULL)" if "user_id" in position_columns else "1=1"
        position_rows = _query_rows(
            conn,
            f"""
            SELECT {select_list}
            FROM portfolio_positions pp
            WHERE {user_clause} AND COALESCE(pp.qty, 0) <> 0
            ORDER BY COALESCE(pp.mkt_value, 0) DESC, pp.symbol ASC
            """,
            {"uid": user_id},
        )

        symbols = sorted({str(row.get("symbol") or "").upper().strip() for row in position_rows if row.get("symbol")})
        price_marks = _latest_price_marks(conn, symbols, region) if table_names["market_price_daily"] else {}
        positions: list[dict[str, Any]] = []
        for raw in position_rows:
            symbol = str(raw.get("symbol") or "").upper().strip()
            qty = _float(raw.get("qty")) or 0.0
            stored_price = _float(raw.get("mkt_price"))
            stored_value = _float(raw.get("mkt_value"))
            mark = price_marks.get(symbol)
            price = stored_price if stored_price not in (None, 0.0) else _float(mark.get("close")) if mark else None
            marked_value = stored_value if stored_value not in (None, 0.0) else qty * price if price is not None else None
            positions.append({
                "account_id": str(raw.get("account_id") or ""),
                "symbol": symbol,
                "qty": qty,
                "avg_cost": _float(raw.get("avg_cost")),
                "mkt_price": price,
                "marked_value": marked_value,
                "currency": raw.get("currency") or "USD",
                "updated_at": _iso(raw.get("updated_at")),
                "source": raw.get("source"),
                "purchase_date": _iso(raw.get("purchase_date")),
                "stored_mark": stored_value not in (None, 0.0) or stored_price not in (None, 0.0),
                "price_source": "position_snapshot" if stored_value not in (None, 0.0) or stored_price not in (None, 0.0) else "market_price_daily" if mark else None,
                "price_as_of": _iso(raw.get("updated_at")) if stored_value not in (None, 0.0) or stored_price not in (None, 0.0) else _iso(mark.get("ts")) if mark else None,
            })

        values: defaultdict[str, float] = defaultdict(float)
        for row in positions:
            values[row["symbol"]] += abs(_float(row.get("marked_value")) or 0.0)
        sectors = _sector_snapshot(conn, symbols, values, inspector) if table_names["screen_results"] else {
            "available": False,
            "covered_names": 0,
            "missing_names": len(symbols),
            "missing_value": round(sum(values.values()), 2),
        }

        accounts = sorted({row["account_id"] for row in positions if row.get("account_id")})
        broker_connections: list[dict[str, Any]] = []
        if table_names["broker_connections"]:
            broker_columns = _columns(inspector, "broker_connections")
            fields = [
                column for column in (
                    "connection_id", "broker", "display_name", "account_id",
                    "status", "last_sync_at", "last_error", "created_at",
                ) if column in broker_columns
            ]
            broker_connections = _query_rows(
                conn,
                f"SELECT {', '.join(fields)} FROM broker_connections WHERE user_id = :uid ORDER BY created_at DESC",
                {"uid": user_id},
            )
            for row in broker_connections:
                row.pop("connection_id", None)
                for key in ("last_sync_at", "created_at"):
                    if key in row:
                        row[key] = _iso(row[key])

        lots_count = 0
        lots_summary: dict[str, Any] = {"available": table_names["portfolio_lots"], "count": 0}
        if table_names["portfolio_lots"]:
            lots_columns = _columns(inspector, "portfolio_lots")
            filters = "user_id = :uid" if "user_id" in lots_columns else "1=1"
            lot_rows = _query_rows(
                conn,
                f"SELECT COUNT(*) AS count, MIN(trade_date) AS first_trade_date, MAX(trade_date) AS last_trade_date FROM portfolio_lots WHERE {filters}",
                {"uid": user_id},
            )
            lots = lot_rows[0] if lot_rows else {}
            lots_count = int(lots.get("count") or 0)
            lots_summary = {
                "available": True,
                "count": lots_count,
                "first_trade_date": _iso(lots.get("first_trade_date")),
                "last_trade_date": _iso(lots.get("last_trade_date")),
            }

        realized_count = 0
        realized_summary: dict[str, Any] = {"available": table_names["realized_gains"], "count": 0}
        if table_names["realized_gains"]:
            gain_rows = _query_rows(
                conn,
                "SELECT COUNT(*) AS count, COALESCE(SUM(gain_loss), 0) AS gain_loss FROM realized_gains WHERE user_id = :uid",
                {"uid": user_id},
            )
            gains = gain_rows[0] if gain_rows else {}
            realized_count = int(gains.get("count") or 0)
            realized_summary = {
                "available": True,
                "count": realized_count,
                "gain_loss": round(_float(gains.get("gain_loss")) or 0.0, 2),
            }

        transaction_tables = [
            name for name in ("portfolio_transactions", "transactions", "broker_transactions")
            if bool(inspector.has_table(name))
        ]
        transaction_counts: dict[str, int] = {}
        for table in transaction_tables:
            transaction_columns = _columns(inspector, table)
            if "user_id" in transaction_columns:
                transaction_filter = "user_id = :uid"
                transaction_params: dict[str, Any] = {"uid": user_id}
                transaction_expanding = None
            elif "account_id" in transaction_columns and accounts:
                transaction_filter = "account_id IN :accounts"
                transaction_params = {"accounts": accounts}
                transaction_expanding = "accounts"
            else:
                transaction_filter = "1=1"
                transaction_params = {}
                transaction_expanding = None
            try:
                count_rows = _query_rows(
                    conn,
                    f"SELECT COUNT(*) AS count FROM {table} WHERE {transaction_filter}",
                    transaction_params,
                    expanding=transaction_expanding,
                )
                transaction_counts[table] = int((count_rows[0] if count_rows else {}).get("count") or 0)
            except Exception:
                transaction_counts[table] = -1

    concentration = concentration_metrics(positions)
    gross = concentration["gross_marked_value"]
    for row in positions:
        value = abs(_float(row.get("marked_value")) or 0.0)
        row["weight"] = round(value / gross, 6) if gross else None
    positions_sorted = sorted(positions, key=lambda row: abs(_float(row.get("marked_value")) or 0.0), reverse=True)
    position_dates = [date for date in (_parse_datetime(row.get("updated_at")) for row in positions) if date]
    mark_dates = [date for date in (_parse_datetime(mark.get("ts")) for mark in price_marks.values()) if date]
    latest_position = max(position_dates, default=None)
    latest_mark = max(mark_dates, default=None)
    cost_basis = sum(abs(row["qty"] * row["avg_cost"]) for row in positions if row.get("avg_cost") is not None)
    now = _parse_datetime(now) or datetime.now(timezone.utc)
    gaps = build_evidence_gaps(
        positions=positions,
        price_marks=price_marks,
        tables=table_names,
        lots_count=lots_count,
        realized_gains_count=realized_count,
        transaction_tables=transaction_tables,
        sector_coverage=sectors,
        now=now,
        transaction_rows_count=(
            None
            if any(count < 0 for count in transaction_counts.values())
            else sum(transaction_counts.values())
        ),
        latest_position_snapshot=latest_position,
    )

    return {
        "audit": {
            "as_of": now.isoformat(),
            "email": email.strip().lower(),
            "region": region,
            "read_only": True,
            "user_matches": len(users),
        },
        "accounts": {
            "position_accounts": accounts,
            "broker_connections": broker_connections,
            "count": len(accounts),
        },
        "portfolio": {
            "positions_count": len(positions),
            "gross_marked_value": gross,
            "net_marked_value": round(sum(_float(row.get("marked_value")) or 0.0 for row in positions), 2),
            "cost_basis_estimate": round(cost_basis, 2),
            "latest_position_snapshot": _iso(latest_position),
            "latest_market_mark": _iso(latest_mark),
            "concentration": concentration,
            "top_positions": positions_sorted[:10],
            "sector": sectors,
        },
        "evidence": {
            "tables": table_names,
            "lots": lots_summary,
            "realized_gains": realized_summary,
            "transaction_tables": transaction_tables,
            "transaction_counts": transaction_counts,
            "market_price_marks": {
                "symbols_with_marks": len(price_marks),
                "symbols_without_marks": sorted(set(symbols) - set(price_marks)),
            },
            "gaps": gaps,
        },
        "decision_use": {
            "strategy_design_allowed": True,
            "strategy_design_confidence": "provisional" if gaps else "verified",
            "capital_deployment_allowed": not gaps,
            "blocking_gap_count": len(gaps),
            "next_step": "reconcile broker cash, fixed income, liabilities, tax lots, and transaction history before capital deployment" if gaps else "proceed to investable-universe and allocation design",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only account truth audit for the fund starting portfolio")
    parser.add_argument("--email", required=True, help="Account owner email to resolve")
    parser.add_argument("--region", default="us", help="Price-mark region (default: us)")
    parser.add_argument("--json-out", help="Optional path for the JSON report")
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    try:
        report = audit_starting_portfolio(get_engine(), args.email, region=args.region)
    except Exception as exc:
        print(f"audit failed: {exc}", file=sys.stderr)
        return 1
    rendered = json.dumps(report, indent=2, default=str)
    print(rendered)
    if args.json_out:
        pathlib.Path(args.json_out).write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
