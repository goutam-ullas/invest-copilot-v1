"""Read-only Stage 2 audit for the fund's canonical data and measurement layer.

The command inspects existing database evidence only. It never downloads data,
creates tables, updates rows, or treats split-adjusted ``close`` as total return.

    python scripts/audit_fund_data_foundation.py \
      --owner-config config/fund_owners/example.json \
      --json-out ../../docs/fund/data-foundation-stage2-2026-08-03.json
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import bindparam, inspect, text

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.audit_starting_portfolio import _ensure_env  # noqa: E402
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH, load_owner_profile  # noqa: E402


MIN_HISTORY_YEARS = 10.0
MIN_MONTHS = 120
TARGET_SERIES: dict[str, dict[str, list[str]]] = {
    "global_equity": {"exact": ["ACWI", "VT"], "proxy": ["SPY", "EFA", "EEM"]},
    "three_month_t_bills": {"exact": ["BIL", "SGOV"], "proxy": ["SHV", "SHY"]},
    "nominal_treasuries": {"exact": ["IEF", "TLT"], "proxy": ["GOVT", "AGG"]},
    "tips": {"exact": ["TIP", "SCHP"], "proxy": ["VTIP"]},
    "gold": {"exact": ["GLD", "IAU"], "proxy": ["GLDM"]},
    "commodities": {"exact": ["DBC", "PDBC"], "proxy": ["DBA", "USO"]},
    "managed_futures": {"exact": ["DBMF", "KMLM"], "proxy": ["WTMF", "FMF"]},
}


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _columns(inspector, table: str) -> set[str]:
    if not inspector.has_table(table):
        return set()
    return {str(column["name"]) for column in inspector.get_columns(table)}


def _rows(conn, sql: str, params: dict[str, Any] | None = None, *, expanding: str | None = None) -> list[dict[str, Any]]:
    statement = text(sql)
    if expanding:
        statement = statement.bindparams(bindparam(expanding, expanding=True))
    return [dict(row) for row in conn.execute(statement, params or {}).mappings().all()]


def _months(first: Any, last: Any) -> int:
    try:
        a, b = str(first)[:7], str(last)[:7]
        ay, am = map(int, a.split("-"))
        by, bm = map(int, b.split("-"))
        return max((by - ay) * 12 + bm - am + 1, 0)
    except (TypeError, ValueError):
        return 0


def _requirement(requirement_id: str, passed: bool, evidence: dict[str, Any], blockers: list[str]) -> dict[str, Any]:
    return {
        "id": requirement_id,
        "status": "pass" if passed else "fail",
        "evidence": evidence,
        "blockers": blockers,
    }


def _price_coverage(conn, inspector) -> tuple[dict[str, Any], list[str]]:
    columns = _columns(inspector, "market_price_daily")
    required = {"symbol", "region", "ts", "close_tr"}
    if not required.issubset(columns):
        blocker = "market_price_daily_missing_required_total_return_columns"
        return {
            sleeve: {"status": "fail", "series": [], "blockers": [blocker]}
            for sleeve in TARGET_SERIES
        }, [blocker]

    symbols = sorted({symbol for groups in TARGET_SERIES.values() for names in groups.values() for symbol in names})
    data = _rows(
        conn,
        """
        SELECT UPPER(symbol) AS symbol, ts, close_tr, source
        FROM market_price_daily
        WHERE region = 'us' AND UPPER(symbol) IN :symbols AND close_tr IS NOT NULL
        ORDER BY UPPER(symbol), ts
        """,
        {"symbols": symbols},
        expanding="symbols",
    )
    grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in data:
        grouped[str(row["symbol"])].append(row)

    sleeves: dict[str, Any] = {}
    blockers: list[str] = []
    for sleeve, groups in TARGET_SERIES.items():
        series = []
        usable = []
        for quality, names in groups.items():
            for symbol in names:
                observations = grouped.get(symbol, [])
                dates = [row["ts"] for row in observations]
                month_count = len({str(value)[:7] for value in dates})
                span_months = _months(min(dates), max(dates)) if dates else 0
                positive = all(float(row["close_tr"]) > 0 and math.isfinite(float(row["close_tr"])) for row in observations)
                item = {
                    "symbol": symbol,
                    "classification": quality,
                    "source_table": "market_price_daily.close_tr",
                    "sources": sorted({str(row.get("source") or "unknown") for row in observations}),
                    "observations": len(observations),
                    "monthly_observations": month_count,
                    "first_date": _iso(min(dates)) if dates else None,
                    "last_date": _iso(max(dates)) if dates else None,
                    "span_years": round(span_months / 12, 2),
                    "positive_finite": positive,
                    "usable_for_ten_year_measurement": month_count >= MIN_MONTHS and span_months >= MIN_MONTHS and positive,
                }
                series.append(item)
                if item["usable_for_ten_year_measurement"]:
                    usable.append(item)
        passed = bool(usable)
        sleeve_blockers = [] if passed else [f"{sleeve}_lacks_ten_year_total_return_series"]
        blockers.extend(sleeve_blockers)
        sleeves[sleeve] = {
            "status": "pass" if passed else "fail",
            "best_available": max(series, key=lambda item: item["monthly_observations"]) if series else None,
            "usable_series": [item["symbol"] for item in usable],
            "series": series,
            "blockers": sleeve_blockers,
        }
    return sleeves, blockers


def _close_tr_integrity(conn, inspector) -> dict[str, Any]:
    columns = _columns(inspector, "market_price_daily")
    if not {"symbol", "region", "ts", "close_tr"}.issubset(columns):
        return _requirement("close_tr_integrity", False, {"table": "market_price_daily"}, ["close_tr_not_auditable"])
    symbols = sorted({symbol for groups in TARGET_SERIES.values() for names in groups.values() for symbol in names})
    rows = _rows(
        conn,
        """SELECT UPPER(symbol) AS symbol, ts, close_tr, close, source
           FROM market_price_daily
           WHERE region='us' AND UPPER(symbol) IN :symbols ORDER BY UPPER(symbol), ts""",
        {"symbols": symbols},
        expanding="symbols",
    )
    seen: set[tuple[str, str]] = set()
    duplicate_keys = 0
    nonpositive = 0
    tr_rows = 0
    close_only_rows = 0
    by_symbol: defaultdict[str, dict[str, int]] = defaultdict(lambda: {"rows": 0, "close_tr_rows": 0})
    for row in rows:
        symbol, date = str(row["symbol"]), str(row["ts"])
        key = (symbol, date)
        duplicate_keys += int(key in seen)
        seen.add(key)
        by_symbol[symbol]["rows"] += 1
        if row.get("close_tr") is None:
            close_only_rows += int(row.get("close") is not None)
        else:
            tr_rows += 1
            value = float(row["close_tr"])
            nonpositive += int(not math.isfinite(value) or value <= 0)
            by_symbol[symbol]["close_tr_rows"] += 1
    passed = tr_rows > 0 and duplicate_keys == 0 and nonpositive == 0
    blockers = []
    if tr_rows == 0:
        blockers.append("no_target_close_tr_rows")
    if duplicate_keys:
        blockers.append("duplicate_symbol_date_keys_in_target_series")
    if nonpositive:
        blockers.append("nonpositive_or_nonfinite_close_tr_values")
    return _requirement("close_tr_integrity", passed, {
        "source_table": "market_price_daily.close_tr",
        "target_rows": len(rows),
        "close_tr_rows": tr_rows,
        "close_only_rows_not_used_as_total_return": close_only_rows,
        "duplicate_keys": duplicate_keys,
        "nonpositive_or_nonfinite": nonpositive,
        "by_symbol": dict(sorted(by_symbol.items())),
    }, blockers)


def _inflation_coverage(conn, inspector) -> dict[str, Any]:
    table = "macro_fred_series"
    columns = _columns(inspector, table)
    if not {"region", "series_id", "date", "value"}.issubset(columns):
        return _requirement("point_in_time_inflation", False, {"source_table": table}, ["inflation_series_not_auditable"])
    rows = _rows(conn, """SELECT date, value, source_ref, payload_json, created_at, updated_at
                            FROM macro_fred_series
                            WHERE region='us' AND series_id='CPIAUCSL' AND value IS NOT NULL ORDER BY date""")
    dates = [row["date"] for row in rows]
    vintage_columns = sorted(columns.intersection({"vintage_date", "realtime_start", "available_at", "published_at"}))
    payload_has_vintage = any(
        any(token in str(row.get("payload_json") or "").lower() for token in ("realtime_start", "vintage_date", "available_at"))
        for row in rows[:100]
    )
    span_months = _months(min(dates), max(dates)) if dates else 0
    level_coverage = len({str(value)[:7] for value in dates}) >= MIN_MONTHS and span_months >= MIN_MONTHS
    vintage_coverage = bool(vintage_columns or payload_has_vintage)
    passed = level_coverage and vintage_coverage
    blockers = []
    if not level_coverage:
        blockers.append("cpi_level_history_under_ten_years")
    if not vintage_coverage:
        blockers.append("cpi_observation_vintages_or_release_availability_missing")
    return _requirement("point_in_time_inflation", passed, {
        "source_table": "macro_fred_series",
        "series_id": "CPIAUCSL",
        "observations": len(rows),
        "monthly_observations": len({str(value)[:7] for value in dates}),
        "first_date": _iso(min(dates)) if dates else None,
        "last_date": _iso(max(dates)) if dates else None,
        "span_years": round(span_months / 12, 2),
        "source_refs": sorted({str(row.get("source_ref") or "unknown") for row in rows}),
        "vintage_columns": vintage_columns,
        "vintage_metadata_in_sampled_payloads": payload_has_vintage,
    }, blockers)


def _table_evidence(conn, inspector, names: list[str], date_candidates: list[str]) -> list[dict[str, Any]]:
    evidence = []
    for table in names:
        columns = _columns(inspector, table)
        if not columns:
            continue
        date_column = next((name for name in date_candidates if name in columns), None)
        fields = "COUNT(*) AS count"
        if date_column:
            fields += f", MIN({date_column}) AS first_date, MAX({date_column}) AS last_date"
        result = _rows(conn, f"SELECT {fields} FROM {table}")[0]
        evidence.append({"table": table, "columns": sorted(columns), **{key: _iso(value) for key, value in result.items()}})
    return evidence


def _account_comparability(conn, inspector, email: str) -> dict[str, Any]:
    if not inspector.has_table("app_users"):
        return _requirement("starting_account_comparability", False, {}, ["app_users_missing"])
    users = _rows(conn, "SELECT id FROM app_users WHERE LOWER(email)=LOWER(:email)", {"email": email})
    if len(users) != 1:
        return _requirement("starting_account_comparability", False, {"email_matches": len(users)}, ["starting_user_not_uniquely_resolved"])
    uid = str(users[0]["id"])
    evidence: dict[str, Any] = {"email_matches": 1}
    counts: dict[str, int | None] = {}
    for table in ("portfolio_positions", "portfolio_lots", "realized_gains", "portfolio_transactions"):
        columns = _columns(inspector, table)
        if "user_id" in columns:
            counts[table] = int(_rows(conn, f"SELECT COUNT(*) AS count FROM {table} WHERE CAST(user_id AS TEXT)=:uid", {"uid": uid})[0]["count"])
        else:
            counts[table] = None
    evidence["scoped_row_counts"] = counts
    history = _table_evidence(conn, inspector, ["portfolio_nav_history", "account_nav_history", "portfolio_cash_flows"], ["date", "asof_date", "ts"])
    evidence["nav_and_flow_artifacts"] = history
    passed = bool(history) and all(int(item.get("count") or 0) > 0 for item in history)
    blockers = [] if passed else ["starting_account_lacks_canonical_nav_and_external_flow_history"]
    if not counts.get("portfolio_lots") and not counts.get("portfolio_transactions"):
        blockers.append("starting_account_transaction_history_missing_or_empty")
    return _requirement("starting_account_comparability", passed and len(blockers) == 0, evidence, blockers)


def audit_fund_data_foundation(engine, email: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Return a fail-closed Stage 2 report using SELECT/inspection operations only."""
    now = now or datetime.now(timezone.utc)
    inspector = inspect(engine)
    with engine.connect() as conn:
        sleeves, sleeve_blockers = _price_coverage(conn, inspector)
        asset_coverage = _requirement("cross_asset_total_return_coverage", not sleeve_blockers, {
            "minimum_history_years": MIN_HISTORY_YEARS,
            "minimum_monthly_observations": MIN_MONTHS,
            "sleeves": sleeves,
        }, sleeve_blockers)
        integrity = _close_tr_integrity(conn, inspector)
        inflation = _inflation_coverage(conn, inspector)

        benchmark_tables = _table_evidence(conn, inspector, [
            "fund_benchmark_history", "benchmark_history", "portfolio_benchmark_history"
        ], ["date", "asof_date", "ts", "period_end"])
        benchmark = _requirement("canonical_benchmark_history", bool(benchmark_tables) and any(int(item.get("count") or 0) >= MIN_MONTHS for item in benchmark_tables), {
            "artifacts": benchmark_tables,
            "required": "versioned fund benchmark total-return history with constituent/method provenance",
        }, [] if benchmark_tables and any(int(item.get("count") or 0) >= MIN_MONTHS for item in benchmark_tables) else ["canonical_fund_benchmark_history_missing_or_short"])

        account = _account_comparability(conn, inspector, email)

        cost_tables = _table_evidence(conn, inspector, ["fund_cost_assumptions", "transaction_cost_model", "etf_reference"], ["asof_date", "updated_at", "created_at"])
        tax_tables = _table_evidence(conn, inspector, ["tax_config", "portfolio_lots", "realized_gains"], ["trade_date", "sell_date", "updated_at"])
        has_cost_model = any(item["table"] in {"fund_cost_assumptions", "transaction_cost_model"} and int(item.get("count") or 0) > 0 for item in cost_tables)
        has_tax_evidence = any(item["table"] == "tax_config" and int(item.get("count") or 0) > 0 for item in tax_tables) and any(item["table"] == "portfolio_lots" and int(item.get("count") or 0) > 0 for item in tax_tables)
        costs_tax = _requirement("cost_and_tax_inputs", has_cost_model and has_tax_evidence, {
            "cost_artifacts": cost_tables,
            "tax_artifacts": tax_tables,
            "expense_ratios_alone_are_not_a_transaction_cost_model": True,
        }, [blocker for condition, blocker in ((has_cost_model, "fund_transaction_cost_and_slippage_model_missing"), (has_tax_evidence, "account_tax_configuration_or_lots_missing")) if not condition])

        ledger_tables = _table_evidence(conn, inspector, [
            "portfolio_nav_history", "portfolio_cash_flows", "fund_performance_ledger",
            "performance_attribution", "portfolio_analytics_snapshot"
        ], ["date", "asof_date", "ts", "period_end", "computed_at"])
        names = {item["table"] for item in ledger_tables if int(item.get("count") or 0) > 0}
        canonical_names = {"portfolio_nav_history", "portfolio_cash_flows", "fund_performance_ledger"}
        ledger = _requirement("canonical_ledger_and_performance_measurement", canonical_names.issubset(names), {
            "artifacts": ledger_tables,
            "required_artifacts": sorted(canonical_names),
            "measurement_contract": ["daily NAV", "dated external flows", "TWR", "MWR", "benchmark return", "fees/costs/taxes", "versioned corrections"],
        }, [] if canonical_names.issubset(names) else ["canonical_nav_flow_and_performance_ledgers_incomplete"])

    requirements = [asset_coverage, integrity, inflation, benchmark, account, costs_tax, ledger]
    blockers = sorted({blocker for item in requirements for blocker in item["blockers"]})
    passed = all(item["status"] == "pass" for item in requirements)
    return {
        "stage": {"number": 2, "name": "canonical_data_and_measurement", "status": "pass" if passed else "fail_closed"},
        "audit": {
            "as_of": now.astimezone(timezone.utc).isoformat(),
            "email": email.strip().lower(),
            "read_only": True,
            "database_dialect": engine.dialect.name,
            "production_data_mutated": False,
            "external_data_fetched": False,
        },
        "requirements": requirements,
        "summary": {
            "passed": sum(item["status"] == "pass" for item in requirements),
            "failed": sum(item["status"] == "fail" for item in requirements),
            "total": len(requirements),
            "blocking_reasons": blockers,
            "downstream_gates_allowed": passed,
            "decision": "Stage 2 complete" if passed else "Stage 3 foundation work may continue, but do not accept Stage 3 or release candidate selection",
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Stage 2 canonical data audit")
    parser.add_argument("--owner-config", type=pathlib.Path, default=DEFAULT_OWNER_PROFILE_PATH)
    parser.add_argument("--email", help="Explicit portfolio lookup override")
    parser.add_argument("--json-out", type=pathlib.Path)
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    try:
        profile = load_owner_profile(args.owner_config)
        email = args.email or profile.primary_portfolio_email
        report = audit_fund_data_foundation(get_engine(), email)
        report["audit"]["owner_profile_id"] = profile.profile_id
    except Exception as exc:
        report = {
            "stage": {"number": 2, "name": "canonical_data_and_measurement", "status": "fail_closed"},
            "audit": {"as_of": datetime.now(timezone.utc).isoformat(), "email": (args.email or "unresolved").lower(), "read_only": True},
            "requirements": [],
            "summary": {"passed": 0, "failed": 1, "total": 1, "blocking_reasons": [f"database_audit_failed:{type(exc).__name__}"], "downstream_gates_allowed": False},
        }
    encoded = json.dumps(report, indent=2, sort_keys=True, default=str) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    return 0 if report["stage"]["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
