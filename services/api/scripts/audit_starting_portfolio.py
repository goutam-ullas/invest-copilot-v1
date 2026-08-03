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


def _mark_age_days(value: Any, now: datetime) -> float | None:
    mark_dt = _parse_datetime(value)
    if mark_dt is None:
        return None
    return round(max((now - mark_dt).total_seconds(), 0.0) / 86400, 2)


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


def build_valuation_summary(
    positions: list[dict[str, Any]],
    price_marks: dict[str, dict[str, Any]],
    *,
    now: datetime,
    stale_after_days: int = 5,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Keep broker and daily-market valuations independent and fail canonical valuation closed."""
    enriched: list[dict[str, Any]] = []
    broker_values: list[float] = []
    daily_values: list[float] = []
    broker_dates: list[datetime] = []
    daily_dates: list[datetime] = []
    stale_symbols: list[str] = []
    missing_symbols: list[str] = []
    by_symbol: list[dict[str, Any]] = []

    for raw in positions:
        symbol = str(raw.get("symbol") or "").upper().strip()
        qty = _float(raw.get("qty")) or 0.0
        broker_price = _float(raw.get("mkt_price"))
        stored_value = _float(raw.get("mkt_value"))
        broker_value = stored_value if stored_value is not None else qty * broker_price if broker_price is not None else None
        broker_as_of = _parse_datetime(raw.get("updated_at"))
        mark = price_marks.get(symbol)
        daily_price = _float(mark.get("close")) if mark else None
        daily_value = qty * daily_price if daily_price is not None else None
        daily_as_of = _parse_datetime(mark.get("ts")) if mark else None
        age_days = _mark_age_days(daily_as_of, now)
        stale = age_days is not None and age_days > stale_after_days

        if broker_value is not None:
            broker_values.append(broker_value)
        if broker_as_of is not None:
            broker_dates.append(broker_as_of)
        if daily_value is None:
            missing_symbols.append(symbol)
        else:
            daily_values.append(daily_value)
        if daily_as_of is not None:
            daily_dates.append(daily_as_of)
        if stale:
            stale_symbols.append(symbol)

        enriched.append({
            "account_id": str(raw.get("account_id") or ""),
            "symbol": symbol,
            "qty": qty,
            "avg_cost": _float(raw.get("avg_cost")),
            "currency": raw.get("currency") or "USD",
            "source": raw.get("source"),
            "purchase_date": _iso(raw.get("purchase_date")),
            "broker_snapshot": {
                "price": broker_price,
                "value": broker_value,
                "as_of": _iso(broker_as_of),
            },
            "daily_market": {
                "price": daily_price,
                "value": daily_value,
                "as_of": _iso(daily_as_of),
                "source": mark.get("source") if mark else None,
                "age_days": age_days,
                "stale": stale if daily_as_of is not None else None,
            },
        })
        by_symbol.append({
            "symbol": symbol,
            "covered": daily_value is not None,
            "as_of": _iso(daily_as_of),
            "age_days": age_days,
            "stale": stale if daily_as_of is not None else None,
        })

    total_positions = len(enriched)
    covered_positions = len(daily_values)
    complete = total_positions > 0 and covered_positions == total_positions
    canonical_status = "current" if complete and not stale_symbols else "stale" if complete else "incomplete"
    canonical_net = round(sum(daily_values), 2) if complete else None
    canonical_gross = round(sum(abs(value) for value in daily_values), 2) if complete else None

    return enriched, {
        "broker_snapshot": {
            "gross_value": round(sum(abs(value) for value in broker_values), 2),
            "net_value": round(sum(broker_values), 2),
            "positions_covered": len(broker_values),
            "positions_total": total_positions,
            "coverage_ratio": round(len(broker_values) / total_positions, 6) if total_positions else None,
            "oldest_as_of": _iso(min(broker_dates)) if broker_dates else None,
            "latest_as_of": _iso(max(broker_dates)) if broker_dates else None,
        },
        "latest_daily_market": {
            "gross_value_of_covered_positions": round(sum(abs(value) for value in daily_values), 2),
            "net_value_of_covered_positions": round(sum(daily_values), 2),
            "positions_covered": covered_positions,
            "positions_total": total_positions,
            "coverage_ratio": round(covered_positions / total_positions, 6) if total_positions else None,
            "symbols_missing": sorted(set(missing_symbols)),
            "symbols_stale": sorted(set(stale_symbols)),
            "oldest_mark": _iso(min(daily_dates)) if daily_dates else None,
            "latest_mark": _iso(max(daily_dates)) if daily_dates else None,
            "by_symbol": sorted(by_symbol, key=lambda item: item["symbol"]),
        },
        "canonical": {
            "source": "market_price_daily",
            "status": canonical_status,
            "gross_value": canonical_gross,
            "net_value": canonical_net,
            "reason": (
                "complete_and_fresh_daily_market_coverage"
                if canonical_status == "current"
                else "complete_but_stale_daily_market_coverage"
                if canonical_status == "stale"
                else "daily_market_coverage_incomplete"
            ),
        },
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
    elif transaction_rows_count is None:
        gaps.append("transaction_ledger_not_safely_scoped")
    elif transaction_rows_count == 0:
        gaps.append("transaction_ledger_empty")
    if any(_float(row.get("avg_cost")) is None for row in positions):
        gaps.append("cost_basis_missing_for_one_or_more_positions")
    if any(row.get("purchase_date") is None for row in positions):
        gaps.append("purchase_date_missing_for_one_or_more_positions")

    unpriced = [row.get("symbol") for row in positions if row.get("symbol") not in price_marks]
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


def _ledger_scope(
    columns: set[str], user_id: str, accounts: list[str]
) -> tuple[str, dict[str, Any], str | None] | None:
    """Return an ownership predicate, or None when a ledger cannot be safely scoped."""
    if "user_id" in columns:
        return "user_id = :uid", {"uid": user_id}, None
    if "account_id" in columns and accounts:
        return "account_id IN :accounts", {"accounts": accounts}, "accounts"
    return None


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

    now = _parse_datetime(now) or datetime.now(timezone.utc)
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
        if len(users) != 1:
            raise RuntimeError(f"Multiple app users found for {email!r}; email identity is ambiguous")
        user = users[0]
        user_id = str(user["id"])

        position_columns = _columns(inspector, "portfolio_positions")
        selected = [column for column in POSITION_COLUMNS if column in position_columns]
        if not {"account_id", "symbol", "user_id", "qty"}.issubset(selected):
            raise RuntimeError("portfolio_positions is missing account_id, symbol, user_id, or qty")
        select_list = ", ".join(f"pp.{column}" for column in selected)
        position_rows = _query_rows(
            conn,
            f"""
            SELECT {select_list}
            FROM portfolio_positions pp
            WHERE pp.user_id = :uid AND COALESCE(pp.qty, 0) <> 0
            ORDER BY COALESCE(pp.mkt_value, 0) DESC, pp.symbol ASC
            """,
            {"uid": user_id},
        )

        symbols = sorted({str(row.get("symbol") or "").upper().strip() for row in position_rows if row.get("symbol")})
        price_marks = _latest_price_marks(conn, symbols, region) if table_names["market_price_daily"] else {}
        positions, valuations = build_valuation_summary(position_rows, price_marks, now=now)

        values: defaultdict[str, float] = defaultdict(float)
        for row in positions:
            broker_value = _float(row["broker_snapshot"].get("value"))
            values[row["symbol"]] += abs(broker_value or 0.0)
        sectors = _sector_snapshot(conn, symbols, values, inspector) if table_names["screen_results"] else {
            "available": False,
            "covered_names": 0,
            "missing_names": len(symbols),
            "missing_value": round(sum(values.values()), 2),
        }
        sectors["valuation_basis"] = "broker_snapshot"

        accounts = sorted({row["account_id"] for row in positions if row.get("account_id")})
        broker_connections: list[dict[str, Any]] = []
        if table_names["broker_connections"]:
            broker_columns = _columns(inspector, "broker_connections")
            fields = [
                column for column in (
                    "connection_id", "broker", "display_name", "account_id",
                    "status", "last_sync_at", "created_at", "snaptrade_account_id",
                    "snaptrade_authorization_id",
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
        lots_summary: dict[str, Any] = {"available": table_names["portfolio_lots"], "scoped": False, "count": None}
        if table_names["portfolio_lots"]:
            lots_columns = _columns(inspector, "portfolio_lots")
            lot_scope = _ledger_scope(lots_columns, user_id, accounts)
            if lot_scope:
                filters, params, expanding = lot_scope
                lot_rows = _query_rows(
                    conn,
                    f"SELECT COUNT(*) AS count, MIN(trade_date) AS first_trade_date, MAX(trade_date) AS last_trade_date FROM portfolio_lots WHERE {filters}",
                    params,
                    expanding=expanding,
                )
                lots = lot_rows[0] if lot_rows else {}
                lots_count = int(lots.get("count") or 0)
                lots_summary = {
                    "available": True,
                    "scoped": True,
                    "count": lots_count,
                    "first_trade_date": _iso(lots.get("first_trade_date")),
                    "last_trade_date": _iso(lots.get("last_trade_date")),
                }

        realized_count = 0
        realized_summary: dict[str, Any] = {"available": table_names["realized_gains"], "scoped": False, "count": None}
        if table_names["realized_gains"]:
            gain_columns = _columns(inspector, "realized_gains")
            gain_scope = _ledger_scope(gain_columns, user_id, accounts)
            if gain_scope:
                filters, params, expanding = gain_scope
                gain_rows = _query_rows(
                    conn,
                    f"SELECT COUNT(*) AS count, COALESCE(SUM(gain_loss), 0) AS gain_loss FROM realized_gains WHERE {filters}",
                    params,
                    expanding=expanding,
                )
                gains = gain_rows[0] if gain_rows else {}
                realized_count = int(gains.get("count") or 0)
                realized_summary = {
                    "available": True,
                    "scoped": True,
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
            transaction_scope = _ledger_scope(transaction_columns, user_id, accounts)
            if transaction_scope is None:
                transaction_counts[table] = -1
                continue
            transaction_filter, transaction_params, transaction_expanding = transaction_scope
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

    broker_exposures = [
        {"symbol": row["symbol"], "value": row["broker_snapshot"].get("value")}
        for row in positions
    ]
    daily_exposures = [
        {"symbol": row["symbol"], "value": row["daily_market"].get("value")}
        for row in positions
    ]
    broker_concentration = concentration_metrics(broker_exposures, "value")
    daily_concentration = concentration_metrics(daily_exposures, "value")
    canonical_gross = valuations["canonical"]["gross_value"]
    for row in positions:
        daily_value = _float(row["daily_market"].get("value"))
        row["canonical_weight"] = (
            round(abs(daily_value) / canonical_gross, 6)
            if daily_value is not None and canonical_gross
            else None
        )
    positions_sorted = sorted(
        positions,
        key=lambda row: abs(
            _float(row["daily_market"].get("value"))
            if _float(row["daily_market"].get("value")) is not None
            else _float(row["broker_snapshot"].get("value")) or 0.0
        ),
        reverse=True,
    )
    position_dates = [
        date for date in (_parse_datetime(row["broker_snapshot"].get("as_of")) for row in positions) if date
    ]
    latest_position = max(position_dates, default=None)
    cost_basis = sum(abs(row["qty"] * row["avg_cost"]) for row in positions if row.get("avg_cost") is not None)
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
            "cost_basis_estimate": round(cost_basis, 2),
            "valuations": valuations,
            "concentration": {
                "broker_snapshot": broker_concentration,
                "latest_daily_market": daily_concentration,
                "canonical_source": valuations["canonical"]["source"],
                "canonical_status": valuations["canonical"]["status"],
            },
            "top_positions": positions_sorted[:10],
            "sector": sectors,
        },
        "evidence": {
            "tables": table_names,
            "lots": lots_summary,
            "realized_gains": realized_summary,
            "transaction_tables": transaction_tables,
            "transaction_counts": transaction_counts,
            "market_price_marks": valuations["latest_daily_market"],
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
