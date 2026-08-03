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
from app.fund_policy.measurement_config import (  # noqa: E402
    DEFAULT_MEASUREMENT_PROFILE_PATH,
    MeasurementProfile,
    assess_measurement_profile,
    load_measurement_profile,
)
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


def _contract_table_evidence(
    conn,
    inspector,
    table: str,
    required_columns: set[str],
    *,
    date_column: str,
    where_sql: str = "",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    columns = _columns(inspector, table)
    missing = sorted(required_columns - columns)
    evidence: dict[str, Any] = {
        "table": table,
        "required_columns": sorted(required_columns),
        "missing_columns": missing,
        "schema_complete": not missing,
        "count": 0,
        "first_date": None,
        "last_date": None,
    }
    if missing:
        return evidence
    row = _rows(
        conn,
        f"SELECT COUNT(*) AS count, MIN({date_column}) AS first_date, MAX({date_column}) AS last_date "
        f"FROM {table} {where_sql}",
        params,
    )[0]
    evidence.update({key: _iso(value) for key, value in row.items()})
    return evidence


def _canonical_series_coverage(conn, inspector, profile: MeasurementProfile) -> dict[str, Any]:
    table = "fund_measurement_series"
    required = {
        "measurement_profile_id",
        "series_id",
        "observation_date",
        "value",
        "value_type",
        "currency",
        "source_provider",
        "source_vintage",
        "available_at",
        "methodology_version",
        "content_hash",
    }
    columns = _columns(inspector, table)
    missing = sorted(required - columns)
    if missing:
        return _requirement(
            "canonical_policy_series_coverage",
            False,
            {"source_table": table, "missing_columns": missing, "series": {}},
            ["canonical_policy_series_table_missing_or_incomplete"],
        )
    expected = {
        str(item["series_id"]): item for item in profile.payload["policy_benchmarks"]
    }
    rows = _rows(
        conn,
        """SELECT series_id, observation_date, value, value_type, currency,
                  source_provider, source_vintage, available_at, methodology_version, content_hash
           FROM fund_measurement_series
           WHERE measurement_profile_id=:profile_id AND series_id IN :series_ids
           ORDER BY series_id, observation_date, available_at""",
        {"profile_id": profile.profile_id, "series_ids": sorted(expected)},
        expanding="series_ids",
    )
    grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["series_id"])].append(row)
    evidence: dict[str, Any] = {}
    blockers: list[str] = []
    for series_id, benchmark in expected.items():
        observations = grouped.get(series_id, [])
        months = {str(row["observation_date"])[:7] for row in observations}
        keys = [(str(row["observation_date"]), str(row["available_at"])) for row in observations]
        valid_values = all(
            math.isfinite(float(row["value"])) and float(row["value"]) > 0
            for row in observations
        )
        valid_lineage = all(
            row.get("value_type") == "total_return_index"
            and str(row.get("currency") or "").upper() == str(benchmark["currency"]).upper()
            and str(row.get("source_provider") or "") == str(benchmark["provider"])
            and all(str(row.get(field) or "").strip() for field in ("source_vintage", "methodology_version", "content_hash"))
            and str(row["available_at"]) >= str(row["observation_date"])
            for row in observations
        )
        series_ok = (
            len(months) >= MIN_MONTHS
            and len(keys) == len(set(keys))
            and valid_values
            and valid_lineage
        )
        if not series_ok:
            blockers.append(f"canonical_policy_series_incomplete_or_invalid:{benchmark['id']}")
        evidence[benchmark["id"]] = {
            "series_id": series_id,
            "observations": len(observations),
            "monthly_observations": len(months),
            "duplicate_observation_vintages": len(keys) - len(set(keys)),
            "positive_finite": valid_values,
            "lineage_complete": valid_lineage,
        }
    return _requirement(
        "canonical_policy_series_coverage",
        not blockers,
        {"source_table": table, "minimum_monthly_observations": MIN_MONTHS, "series": evidence},
        blockers,
    )


def _canonical_inflation_coverage(conn, inspector, profile: MeasurementProfile) -> dict[str, Any]:
    table = "fund_inflation_vintages"
    required = {
        "measurement_profile_id",
        "geography_code",
        "series_id",
        "observation_month",
        "value",
        "release_type",
        "published_at",
        "source_vintage",
        "content_hash",
    }
    columns = _columns(inspector, table)
    missing = sorted(required - columns)
    if missing:
        return _requirement(
            "point_in_time_inflation",
            False,
            {"source_table": table, "missing_columns": missing},
            ["canonical_inflation_vintage_table_missing_or_incomplete"],
        )
    hurdle = profile.payload["hurdles"]["inflation"]
    rows = _rows(
        conn,
        """SELECT observation_month, value, release_type, published_at, source_vintage, content_hash
           FROM fund_inflation_vintages
           WHERE measurement_profile_id=:profile_id AND geography_code=:geography
             AND series_id=:series_id ORDER BY observation_month, published_at""",
        {
            "profile_id": profile.profile_id,
            "geography": profile.tax_residence_country_code,
            "series_id": hurdle["series_id"],
        },
    )
    first_months = {
        str(row["observation_month"])[:7]
        for row in rows if row.get("release_type") == "first_release"
    }
    revised_months = {
        str(row["observation_month"])[:7]
        for row in rows if row.get("release_type") == "revised"
    }
    valid = all(
        row.get("release_type") in {"first_release", "revised"}
        and math.isfinite(float(row["value"]))
        and str(row["published_at"]) >= str(row["observation_month"])
        and str(row.get("source_vintage") or "").strip()
        and str(row.get("content_hash") or "").strip()
        for row in rows
    )
    passed = len(first_months) >= MIN_MONTHS and len(revised_months) >= MIN_MONTHS and valid
    blockers = [] if passed else ["netherlands_inflation_first_release_and_revision_history_incomplete"]
    return _requirement(
        "point_in_time_inflation",
        passed,
        {
            "source_table": table,
            "series_id": hurdle["series_id"],
            "geography_code": profile.tax_residence_country_code,
            "first_release_months": len(first_months),
            "revised_months": len(revised_months),
            "lineage_complete": valid,
        },
        blockers,
    )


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


def audit_fund_data_foundation(
    engine,
    email: str,
    *,
    owner_profile: Any | None = None,
    measurement_profile: MeasurementProfile | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return a fail-closed Stage 2 report using SELECT/inspection operations only."""
    now = now or datetime.now(timezone.utc)
    inspector = inspect(engine)
    contract = (
        assess_measurement_profile(measurement_profile, owner_profile)
        if measurement_profile is not None and owner_profile is not None
        else _requirement(
            "owner_bound_measurement_contract",
            False,
            {"capital_deployment_authorized": False},
            ["owner_bound_measurement_contract_missing"],
        )
    )
    with engine.connect() as conn:
        sleeves, sleeve_blockers = _price_coverage(conn, inspector)
        asset_coverage = _requirement("cross_asset_total_return_coverage", not sleeve_blockers, {
            "minimum_history_years": MIN_HISTORY_YEARS,
            "minimum_monthly_observations": MIN_MONTHS,
            "sleeves": sleeves,
        }, sleeve_blockers)
        integrity = _close_tr_integrity(conn, inspector)
        canonical_series = (
            _canonical_series_coverage(conn, inspector, measurement_profile)
            if measurement_profile is not None
            else _requirement(
                "canonical_policy_series_coverage",
                False,
                {},
                ["owner_bound_measurement_contract_missing"],
            )
        )
        inflation = (
            _canonical_inflation_coverage(conn, inspector, measurement_profile)
            if measurement_profile is not None
            else _requirement(
                "point_in_time_inflation",
                False,
                {},
                ["owner_bound_measurement_contract_missing"],
            )
        )

        benchmark_evidence = _contract_table_evidence(
            conn,
            inspector,
            "fund_benchmark_history",
            {
                "owner_profile_id", "date", "value", "policy_currency",
                "constituent_version", "methodology_version", "source_vintage",
            },
            date_column="date",
            where_sql="WHERE owner_profile_id=:owner_profile_id",
            params={"owner_profile_id": getattr(owner_profile, "profile_id", "")},
        )
        benchmark_passed = (
            benchmark_evidence["schema_complete"]
            and int(benchmark_evidence["count"] or 0) >= MIN_MONTHS
        )
        benchmark_rows: list[dict[str, Any]] = []
        benchmark_semantics_valid = False
        benchmark_months: set[str] = set()
        if benchmark_evidence["schema_complete"]:
            benchmark_rows = _rows(
                conn,
                """SELECT date, value, policy_currency, constituent_version,
                          methodology_version, source_vintage
                   FROM fund_benchmark_history
                   WHERE owner_profile_id=:owner_profile_id ORDER BY date""",
                {"owner_profile_id": getattr(owner_profile, "profile_id", "")},
            )
            dates = [str(row["date"]) for row in benchmark_rows]
            benchmark_months = {date[:7] for date in dates}
            benchmark_semantics_valid = (
                len(dates) == len(set(dates))
                and len(benchmark_months) >= MIN_MONTHS
                and all(
                    math.isfinite(float(row["value"]))
                    and float(row["value"]) > 0
                    and str(row["policy_currency"] or "").upper() == getattr(owner_profile, "objective_currency", "")
                    and all(str(row.get(field) or "").strip() for field in ("constituent_version", "methodology_version", "source_vintage"))
                    for row in benchmark_rows
                )
            )
        benchmark_passed = benchmark_passed and benchmark_semantics_valid
        benchmark_evidence["monthly_observations"] = len(benchmark_months)
        benchmark_evidence["semantic_validation_passed"] = benchmark_semantics_valid
        benchmark = _requirement(
            "canonical_benchmark_history",
            benchmark_passed,
            {
                "artifact": benchmark_evidence,
                "required": "owner-scoped, versioned policy benchmark total-return history",
            },
            [] if benchmark_passed else ["canonical_fund_benchmark_history_missing_short_or_unversioned"],
        )

        account = _account_comparability(conn, inspector, email)

        owner_profile_id = getattr(owner_profile, "profile_id", "")
        cost_evidence = _contract_table_evidence(
            conn,
            inspector,
            "fund_cost_assumptions",
            {
                "owner_profile_id", "instrument_id", "component", "asof_date",
                "value", "unit", "source", "model_version",
            },
            date_column="asof_date",
            where_sql="WHERE owner_profile_id=:owner_profile_id",
            params={"owner_profile_id": owner_profile_id},
        )
        observed_components: set[str] = set()
        cost_values_valid = False
        if cost_evidence["schema_complete"]:
            cost_rows = _rows(
                conn,
                """SELECT component, value, unit, source, model_version
                   FROM fund_cost_assumptions WHERE owner_profile_id=:owner_profile_id""",
                {"owner_profile_id": owner_profile_id},
            )
            observed_components = {str(row["component"]) for row in cost_rows}
            cost_values_valid = bool(cost_rows) and all(
                math.isfinite(float(row["value"]))
                and float(row["value"]) >= 0
                and all(str(row.get(field) or "").strip() for field in ("unit", "source", "model_version"))
                for row in cost_rows
            )
        expected_components = {
            str(item["id"])
            for item in (measurement_profile.payload["cost_model"]["components"] if measurement_profile else [])
            if item["status"] != "not_applicable"
        }
        missing_cost_components = sorted(expected_components - observed_components)
        has_cost_model = (
            cost_evidence["schema_complete"]
            and int(cost_evidence["count"] or 0) > 0
            and not missing_cost_components
            and cost_values_valid
        )

        tax_evidence = _contract_table_evidence(
            conn,
            inspector,
            "tax_config",
            {
                "owner_profile_id", "jurisdiction", "effective_date",
                "methodology_version", "specialist_confirmed_at",
            },
            date_column="effective_date",
            where_sql="WHERE owner_profile_id=:owner_profile_id AND jurisdiction=:jurisdiction",
            params={
                "owner_profile_id": owner_profile_id,
                "jurisdiction": getattr(owner_profile, "tax_residence_country_code", ""),
            },
        )
        tax_semantics_valid = False
        if tax_evidence["schema_complete"]:
            tax_rows = _rows(
                conn,
                """SELECT methodology_version, specialist_confirmed_at
                   FROM tax_config
                   WHERE owner_profile_id=:owner_profile_id AND jurisdiction=:jurisdiction""",
                {
                    "owner_profile_id": owner_profile_id,
                    "jurisdiction": getattr(owner_profile, "tax_residence_country_code", ""),
                },
            )
            tax_semantics_valid = bool(tax_rows) and all(
                str(row.get("methodology_version") or "").strip()
                and str(row.get("specialist_confirmed_at") or "").strip()
                for row in tax_rows
            )
        users = _rows(conn, "SELECT id FROM app_users WHERE LOWER(email)=LOWER(:email)", {"email": email}) if inspector.has_table("app_users") else []
        lot_count = 0
        if len(users) == 1 and "user_id" in _columns(inspector, "portfolio_lots"):
            lot_count = int(_rows(
                conn,
                "SELECT COUNT(*) AS count FROM portfolio_lots WHERE CAST(user_id AS TEXT)=:uid",
                {"uid": str(users[0]["id"])},
            )[0]["count"])
        has_tax_evidence = (
            tax_evidence["schema_complete"]
            and int(tax_evidence["count"] or 0) > 0
            and tax_semantics_valid
            and lot_count > 0
        )
        cost_tax_blockers = []
        if not has_cost_model:
            cost_tax_blockers.append("fund_transaction_cost_model_missing_incomplete_or_unscoped")
        if missing_cost_components:
            cost_tax_blockers.extend(f"cost_component_evidence_missing:{item}" for item in missing_cost_components)
        if not has_tax_evidence:
            cost_tax_blockers.append("account_tax_configuration_or_lots_missing")
        costs_tax = _requirement(
            "cost_and_tax_inputs",
            has_cost_model and has_tax_evidence,
            {
                "cost_artifact": cost_evidence,
                "observed_cost_components": sorted(observed_components),
                "required_cost_components": sorted(expected_components),
                "cost_values_and_lineage_valid": cost_values_valid,
                "tax_artifact": tax_evidence,
                "tax_semantics_valid": tax_semantics_valid,
                "scoped_lot_count": lot_count,
                "expense_ratios_alone_are_not_a_transaction_cost_model": True,
            },
            cost_tax_blockers,
        )

        ledger_contracts = {
            "portfolio_nav_history": {
                "owner_profile_id", "date", "nav", "currency", "source_version",
            },
            "portfolio_cash_flows": {
                "owner_profile_id", "date", "amount", "currency", "flow_type", "source_version",
            },
            "fund_performance_ledger": {
                "owner_profile_id", "date", "nav", "twr", "mwr", "benchmark_return",
                "costs", "taxes", "methodology_version",
            },
        }
        ledger_tables = [
            _contract_table_evidence(
                conn,
                inspector,
                table,
                columns,
                date_column="date",
                where_sql="WHERE owner_profile_id=:owner_profile_id",
                params={"owner_profile_id": owner_profile_id},
            )
            for table, columns in ledger_contracts.items()
        ]
        ledger_schema_passed = all(
            item["schema_complete"] and int(item["count"] or 0) > 0
            for item in ledger_tables
        )
        ledger_semantics_valid = False
        if ledger_schema_passed:
            nav_rows = _rows(conn, "SELECT date, nav, currency, source_version FROM portfolio_nav_history WHERE owner_profile_id=:owner_profile_id", {"owner_profile_id": owner_profile_id})
            flow_rows = _rows(conn, "SELECT date, amount, currency, flow_type, source_version FROM portfolio_cash_flows WHERE owner_profile_id=:owner_profile_id", {"owner_profile_id": owner_profile_id})
            performance_rows = _rows(conn, "SELECT date, nav, twr, mwr, benchmark_return, costs, taxes, methodology_version FROM fund_performance_ledger WHERE owner_profile_id=:owner_profile_id", {"owner_profile_id": owner_profile_id})
            nav_dates = [str(row["date"]) for row in nav_rows]
            performance_dates = [str(row["date"]) for row in performance_rows]
            ledger_semantics_valid = (
                len(nav_dates) == len(set(nav_dates))
                and len(performance_dates) == len(set(performance_dates))
                and all(
                    math.isfinite(float(row["nav"])) and float(row["nav"]) > 0
                    and str(row["currency"] or "").upper() == getattr(owner_profile, "objective_currency", "")
                    and str(row["source_version"] or "").strip()
                    for row in nav_rows
                )
                and all(
                    math.isfinite(float(row["amount"]))
                    and str(row["currency"] or "").upper() == getattr(owner_profile, "objective_currency", "")
                    and str(row["flow_type"] or "").strip()
                    and str(row["source_version"] or "").strip()
                    for row in flow_rows
                )
                and all(
                    math.isfinite(float(row[field]))
                    for row in performance_rows
                    for field in ("nav", "twr", "mwr", "benchmark_return", "costs", "taxes")
                )
                and all(
                    float(row["nav"]) > 0
                    and float(row["costs"]) >= 0
                    and float(row["taxes"]) >= 0
                    and str(row["methodology_version"] or "").strip()
                    for row in performance_rows
                )
            )
        ledger_passed = ledger_schema_passed and ledger_semantics_valid
        ledger = _requirement(
            "canonical_ledger_and_performance_measurement",
            ledger_passed,
            {
                "artifacts": ledger_tables,
                "required_artifacts": sorted(ledger_contracts),
                "semantic_validation_passed": ledger_semantics_valid,
                "measurement_contract": [
                    "daily NAV", "dated external flows", "TWR", "MWR",
                    "benchmark return", "fees/costs/taxes", "versioned corrections",
                ],
            },
            [] if ledger_passed else ["canonical_nav_flow_and_performance_ledgers_missing_incomplete_or_unscoped"],
        )

    requirements = [
        contract,
        canonical_series,
        asset_coverage,
        integrity,
        inflation,
        benchmark,
        account,
        costs_tax,
        ledger,
    ]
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
    parser.add_argument(
        "--measurement-config",
        type=pathlib.Path,
        default=DEFAULT_MEASUREMENT_PROFILE_PATH,
    )
    parser.add_argument("--email", help="Explicit portfolio lookup override")
    parser.add_argument("--json-out", type=pathlib.Path)
    args = parser.parse_args()
    _ensure_env()
    from app.db import get_engine

    try:
        profile = load_owner_profile(args.owner_config)
        measurement_profile = load_measurement_profile(args.measurement_config)
        email = args.email or profile.primary_portfolio_email
        report = audit_fund_data_foundation(
            get_engine(),
            email,
            owner_profile=profile,
            measurement_profile=measurement_profile,
        )
        report["audit"]["owner_profile_id"] = profile.profile_id
        report["audit"]["measurement_profile_id"] = measurement_profile.profile_id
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
