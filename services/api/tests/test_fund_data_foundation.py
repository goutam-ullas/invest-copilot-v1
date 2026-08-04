"""Stage 2 fund data audit stays read-only and fails closed."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text

from scripts.audit_fund_data_foundation import (
    _signed_account_truth_valid,
    audit_fund_data_foundation,
)
from app.fund_policy.measurement_config import load_measurement_profile, measurement_profile_from_payload
from app.fund_policy.cost_assumptions import APPLICATION_RULE_BY_COMPONENT

pytestmark = pytest.mark.unit


def _accepted_profiles():
    payload = copy.deepcopy(load_measurement_profile().payload)
    payload["owner_profile_id"] = "test_owner"
    payload["hurdles"]["cash"]["history_chain_status"] = "complete"
    for benchmark in payload["policy_benchmarks"]:
        benchmark["decision_status"] = "accepted"
        benchmark["data_access_status"] = "confirmed"
        if "unresolved" in benchmark["provider"].lower():
            benchmark["provider"] = "Fixture Provider"
        benchmark["series_id"] = benchmark["series_id"].replace("_UNRESOLVED", "_FIXTURE").replace("_TO_BE_CONFIRMED", "_FIXTURE")
    for component in payload["cost_model"]["components"]:
        if component["status"] == "unresolved":
            component["status"] = "modeled"
    payload["tax_measurement"]["specialist_confirmation_status"] = "confirmed"
    payload["tax_measurement"]["specialist_evidence_reference"] = "fixture-tax-evidence"
    payload["acceptance"] = {
        "data_access_confirmed": True,
        "owner_accepted": True,
        "independent_review_passed": True,
        "data_access_evidence_reference": "fixture-data-access",
        "owner_acceptance_reference": "fixture-owner-acceptance",
        "independent_review_reference": "fixture-independent-review",
    }
    owner = SimpleNamespace(
        profile_id="test_owner",
        primary_portfolio_email="contact@example.com",
        objective_currency="EUR",
        tax_residence_country_code="NL",
    )
    return owner, measurement_profile_from_payload(payload)


def _audit(engine, email="contact@example.com", *, now=None):
    owner, measurement = _accepted_profiles()
    return audit_fund_data_foundation(
        engine,
        email,
        owner_profile=owner,
        measurement_profile=measurement,
        now=now,
    )


def _benchmark_series_id(sleeve: str) -> str:
    _, measurement = _accepted_profiles()
    return next(
        item["series_id"]
        for item in measurement.payload["policy_benchmarks"]
        if item["id"] == sleeve
    )


def _engine(*, complete_prices: bool = True):
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE app_users (id TEXT PRIMARY KEY, email TEXT)"))
        conn.execute(text("INSERT INTO app_users VALUES ('owner', 'contact@example.com')"))
        conn.execute(text("CREATE TABLE portfolio_positions (user_id TEXT, symbol TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_lots (user_id TEXT, trade_date TEXT)"))
        conn.execute(text("CREATE TABLE realized_gains (user_id TEXT, sell_date TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_transactions (user_id TEXT)"))
        conn.execute(text("INSERT INTO portfolio_lots VALUES ('owner', '2016-01-01')"))
        conn.execute(text("INSERT INTO portfolio_transactions VALUES ('owner')"))
        conn.execute(text("CREATE TABLE tax_config (owner_profile_id TEXT, jurisdiction TEXT, effective_date TEXT, methodology_version TEXT, specialist_confirmed_at TEXT, specialist_identity TEXT, evidence_hash TEXT, account_scope_hash TEXT)"))
        conn.execute(text("INSERT INTO tax_config VALUES ('test_owner', 'NL', '2026-08-01', 'v1', '2026-08-01', 'fixture-specialist', :hash, :hash)"), {"hash": "a" * 64})
        conn.execute(text("CREATE TABLE fund_cost_assumptions (owner_profile_id TEXT, instrument_id TEXT, component TEXT, asof_date TEXT, value REAL, unit TEXT, source TEXT, model_version TEXT, evidence_hash TEXT, application_rule TEXT DEFAULT 'deduct_once', evidence_status TEXT DEFAULT 'validated')"))
        conn.execute(text("CREATE TABLE fund_benchmark_history (owner_profile_id TEXT, date TEXT, value REAL, policy_currency TEXT, constituent_version TEXT, methodology_version TEXT, source_vintage TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_nav_history (owner_profile_id TEXT, date TEXT, nav REAL, currency TEXT, source_version TEXT)"))
        conn.execute(text("CREATE TABLE account_nav_history (date TEXT)"))
        conn.execute(text("CREATE TABLE portfolio_cash_flows (owner_profile_id TEXT, date TEXT, amount REAL, currency TEXT, flow_type TEXT, source_version TEXT)"))
        conn.execute(text("CREATE TABLE fund_performance_ledger (owner_profile_id TEXT, date TEXT, nav REAL, twr REAL, mwr REAL, benchmark_return REAL, costs REAL, taxes REAL, methodology_version TEXT)"))
        conn.execute(text("CREATE TABLE fund_measurement_series (measurement_profile_id TEXT, series_id TEXT, observation_date TEXT, value REAL, value_type TEXT, currency TEXT, source_provider TEXT, source_vintage TEXT, available_at TEXT, methodology_version TEXT, content_hash TEXT)"))
        conn.execute(text("CREATE TABLE fund_inflation_vintages (measurement_profile_id TEXT, geography_code TEXT, series_id TEXT, observation_month TEXT, value REAL, release_type TEXT, published_at TEXT, source_vintage TEXT, content_hash TEXT)"))
        conn.execute(text("CREATE TABLE market_price_daily (symbol TEXT, region TEXT, ts TEXT, close REAL, close_tr REAL, source TEXT)"))
        conn.execute(text("CREATE TABLE macro_fred_series (region TEXT, series_id TEXT, date TEXT, value REAL, source_ref TEXT, payload_json TEXT, created_at TEXT, updated_at TEXT, realtime_start TEXT)"))
        start = datetime(2015, 1, 1, tzinfo=timezone.utc)
        exact = ["ACWI", "BIL", "IEF", "TIP", "GLD", "DBC", "DBMF"]
        _, accepted_measurement = _accepted_profiles()
        measurement = accepted_measurement.payload
        benchmark_series = [
            (item["series_id"], item["provider"], item["currency"])
            for item in measurement["policy_benchmarks"]
        ]
        price_rows = []
        monthly_rows = []
        canonical_rows = []
        inflation_rows = []
        daily_rows = []
        modeled_components = [
            item["id"] for item in measurement["cost_model"]["components"]
            if item["status"] != "not_applicable"
        ]
        cost_rows = [
            {
                "instrument": benchmark["id"],
                "component": component,
                "rule": APPLICATION_RULE_BY_COMPONENT[component],
            }
            for benchmark in measurement["policy_benchmarks"]
            for component in modeled_components
        ]
        for month in range(132):
            date = datetime(
                start.year + (start.month - 1 + month) // 12,
                (start.month - 1 + month) % 12 + 1,
                1,
                tzinfo=timezone.utc,
            )
            date_text = date.date().isoformat()
            for symbol in exact:
                if complete_prices or symbol != "DBMF":
                    price_rows.append({"s": symbol, "d": date_text, "v": 100 + month})
            monthly_rows.append({"d": date_text, "v": 240 + month / 10})
            for series_id, provider, currency in benchmark_series:
                canonical_rows.append({
                    "s": series_id,
                    "d": date_text,
                    "v": 100 + month,
                    "c": currency,
                    "p": provider,
                })
            for release_type, lag in (("first_release", 20), ("revised", 50)):
                inflation_rows.append({
                    "d": date_text,
                    "v": 100 + month / 10,
                    "r": release_type,
                    "p": (date + timedelta(days=lag)).date().isoformat(),
                    "source": "ecb:fixture:valid_from:2026-01-01",
                })
        daily_start = datetime(2015, 1, 1, tzinfo=timezone.utc)
        for day in range((datetime(2026, 8, 1, tzinfo=timezone.utc) - daily_start).days + 1):
            date = daily_start + timedelta(days=day)
            value = 100.0 + day / 100.0
            prior = 100.0 + (day - 1) / 100.0
            daily_rows.append({
                "d": date.date().isoformat(),
                "v": value,
                "r": 0.0 if day == 0 else value / prior - 1,
                "m": value / 100.0 - 1,
            })
        conn.execute(text("INSERT INTO market_price_daily VALUES (:s, 'us', :d, :v, :v, 'fixture')"), price_rows)
        conn.execute(text("INSERT INTO macro_fred_series VALUES ('us','CPIAUCSL',:d,:v,'fred','{}',:d,:d,:d)"), monthly_rows)
        conn.execute(text("INSERT INTO fund_measurement_series VALUES ('pilot_project_owner_personal_fund_measurement',:s,:d,:v,'total_return_index',:c,:p,:d,:d,'v1',:hash)"), [{**row, "hash": "c" * 64} for row in canonical_rows])
        conn.execute(text("INSERT INTO fund_inflation_vintages VALUES ('pilot_project_owner_personal_fund_measurement','NL','prc_hicp_midx:NL:CP00',:d,:v,:r,:p,:source,:hash)"), [{**row, "hash": "d" * 64} for row in inflation_rows])
        conn.execute(text("INSERT INTO fund_benchmark_history VALUES ('test_owner',:d,:v,'EUR','v1','v1',:d)"), daily_rows)
        conn.execute(
            text("INSERT INTO fund_cost_assumptions VALUES ('test_owner',:instrument,:component,'2026-08-01',0.0,'fraction','fixture','v1',:hash,:rule,'validated')"),
            [{**row, "hash": "b" * 64} for row in cost_rows],
        )
        conn.execute(text("INSERT INTO portfolio_nav_history VALUES ('test_owner',:d,:v,'EUR','v1')"), daily_rows)
        conn.execute(text("INSERT INTO account_nav_history VALUES (:d)"), monthly_rows)
        conn.execute(text("INSERT INTO portfolio_cash_flows VALUES ('test_owner',:d,0.0,'EUR','owner_external_flow','v1')"), daily_rows)
        conn.execute(text("INSERT INTO fund_performance_ledger VALUES ('test_owner',:d,:v,:r,:m,:r,0.0,0.0,'v1')"), daily_rows)
    return engine


def test_complete_database_evidence_stays_closed_without_validated_acceptances_and_uses_only_reads():
    engine = _engine()
    statements: list[str] = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.lstrip().upper())

    event.listen(engine, "before_cursor_execute", record)
    report = _audit(engine, now=datetime(2026, 8, 3, tzinfo=timezone.utc))

    contract = next(item for item in report["requirements"] if item["id"] == "owner_bound_measurement_contract")
    assert contract["status"] == "fail"
    assert "measurement_contract_distinct_owner_acceptance_validation_required" in contract["blockers"]
    assert report["stage"]["status"] == "fail_closed"
    assert report["summary"]["downstream_gates_allowed"] is False
    assert report["summary"]["candidate_selection_authorized"] is False
    assert report["summary"]["trade_execution_authorized"] is False
    assert all(statement.startswith(("SELECT", "PRAGMA")) for statement in statements)


def test_missing_one_sleeve_fails_cross_asset_requirement_and_stage():
    report = _audit(_engine(complete_prices=False))

    coverage = next(item for item in report["requirements"] if item["id"] == "cross_asset_total_return_coverage")
    assert coverage["status"] == "fail"
    assert coverage["evidence"]["sleeves"]["managed_futures"]["status"] == "fail"
    assert report["stage"]["status"] == "fail_closed"
    assert report["summary"]["downstream_gates_allowed"] is False


def test_split_adjusted_close_never_substitutes_for_total_return():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE market_price_daily SET close_tr=NULL WHERE symbol='TIP'"))
    report = _audit(engine)
    coverage = next(item for item in report["requirements"] if item["id"] == "cross_asset_total_return_coverage")
    integrity = next(item for item in report["requirements"] if item["id"] == "close_tr_integrity")

    assert coverage["evidence"]["sleeves"]["tips"]["status"] == "fail"
    assert integrity["evidence"]["close_only_rows_not_used_as_total_return"] > 0


def test_inflation_levels_without_vintages_fail_point_in_time_requirement():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM fund_inflation_vintages WHERE release_type='first_release'"))
    report = _audit(engine)
    inflation = next(item for item in report["requirements"] if item["id"] == "point_in_time_inflation")

    assert inflation["status"] == "fail"
    assert "netherlands_inflation_first_release_and_revision_history_incomplete" in inflation["blockers"]


def test_inflation_vintages_require_contiguous_months():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text(
            "DELETE FROM fund_inflation_vintages WHERE observation_month='2020-03-01'"
        ))
    report = _audit(engine)
    inflation = next(item for item in report["requirements"] if item["id"] == "point_in_time_inflation")

    assert inflation["status"] == "fail"
    assert inflation["evidence"]["monthly_history_contiguous"] is False


def test_research_only_cost_status_cannot_pass_canonical_gate():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE fund_cost_assumptions SET evidence_status='execution_observation_required'"
        ))
    report = _audit(engine)
    costs = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")

    assert costs["status"] == "fail"
    assert costs["evidence"]["cost_values_and_lineage_valid"] is False


def test_cost_component_application_rule_cannot_be_misassigned():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE fund_cost_assumptions
            SET application_rule='reported_embedded_in_issuer_net_return_do_not_deduct_again'
            WHERE component='market_impact'
        """))
    report = _audit(engine)
    costs = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")

    assert costs["status"] == "fail"
    assert costs["evidence"]["cost_values_and_lineage_valid"] is False


def test_canonical_policy_series_requires_complete_lineage():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE fund_measurement_series SET source_vintage='' WHERE series_id=:series_id"),
            {"series_id": _benchmark_series_id("global_equity")},
        )

    report = _audit(engine)
    coverage = next(item for item in report["requirements"] if item["id"] == "canonical_policy_series_coverage")

    assert coverage["status"] == "fail"
    assert "canonical_policy_series_incomplete_or_invalid:global_equity" in coverage["blockers"]


def test_cost_and_ledger_evidence_must_be_owner_scoped_and_schema_complete():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE fund_cost_assumptions SET owner_profile_id='another_owner'"))
        conn.execute(text("ALTER TABLE fund_performance_ledger RENAME TO old_performance_ledger"))
        conn.execute(text("CREATE TABLE fund_performance_ledger (date TEXT)"))
        conn.execute(text("INSERT INTO fund_performance_ledger VALUES ('2026-08-01')"))

    report = _audit(engine)
    cost_tax = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")
    ledger = next(item for item in report["requirements"] if item["id"] == "canonical_ledger_and_performance_measurement")

    assert cost_tax["status"] == "fail"
    assert "fund_transaction_cost_model_missing_incomplete_or_unscoped" in cost_tax["blockers"]
    assert ledger["status"] == "fail"
    assert "canonical_nav_flow_and_performance_ledgers_missing_incomplete_or_unscoped" in ledger["blockers"]


def test_wrong_currency_benchmark_and_invalid_cost_values_fail_semantics():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE fund_benchmark_history SET policy_currency='USD'"))
        conn.execute(text("UPDATE fund_cost_assumptions SET value=-0.01 WHERE component='market_impact'"))

    report = _audit(engine)
    benchmark = next(item for item in report["requirements"] if item["id"] == "canonical_benchmark_history")
    cost_tax = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")

    assert benchmark["status"] == "fail"
    assert benchmark["evidence"]["artifact"]["semantic_validation_passed"] is False
    assert cost_tax["status"] == "fail"
    assert cost_tax["evidence"]["cost_values_and_lineage_valid"] is False


def test_future_evidence_duplicate_inflation_and_extreme_ledger_returns_fail_closed():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE fund_measurement_series SET available_at='2126-01-01'"))
        conn.execute(text("INSERT INTO fund_inflation_vintages SELECT * FROM fund_inflation_vintages WHERE release_type='first_release' LIMIT 1"))
        conn.execute(text("UPDATE fund_performance_ledger SET twr=999.0"))

    report = _audit(engine, now=datetime(2026, 8, 3, tzinfo=timezone.utc))
    series = next(item for item in report["requirements"] if item["id"] == "canonical_policy_series_coverage")
    inflation = next(item for item in report["requirements"] if item["id"] == "point_in_time_inflation")
    ledger = next(item for item in report["requirements"] if item["id"] == "canonical_ledger_and_performance_measurement")

    assert series["status"] == "fail"
    assert inflation["status"] == "fail"
    assert inflation["evidence"]["duplicate_release_keys"] == 1
    assert ledger["status"] == "fail"
    assert ledger["evidence"]["semantic_validation_passed"] is False


def test_cost_pairs_single_day_ledger_and_placeholder_hashes_fail_closed():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM fund_cost_assumptions WHERE instrument_id='gold' AND component='market_impact'"))
        conn.execute(
            text("UPDATE fund_measurement_series SET content_hash='hash' WHERE series_id=:series_id"),
            {"series_id": _benchmark_series_id("global_equity")},
        )
        conn.execute(text("UPDATE fund_inflation_vintages SET content_hash='hash'"))
        for table in ("portfolio_nav_history", "portfolio_cash_flows", "fund_performance_ledger"):
            conn.execute(text(f"DELETE FROM {table} WHERE date <> '2026-08-01'"))

    report = _audit(engine, now=datetime(2026, 8, 3, tzinfo=timezone.utc))
    cost_tax = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")
    series = next(item for item in report["requirements"] if item["id"] == "canonical_policy_series_coverage")
    inflation = next(item for item in report["requirements"] if item["id"] == "point_in_time_inflation")
    ledger = next(item for item in report["requirements"] if item["id"] == "canonical_ledger_and_performance_measurement")

    assert "cost_pair_evidence_missing:gold:market_impact" in cost_tax["blockers"]
    assert series["status"] == "fail"
    assert inflation["status"] == "fail"
    assert ledger["status"] == "fail"
    assert ledger["evidence"]["daily_frequency_valid"] is True
    assert ledger["evidence"]["semantic_validation_passed"] is False


def test_legacy_cross_asset_diagnostic_rejects_stale_rows():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("UPDATE market_price_daily SET ts='1926-01-01'"))

    report = _audit(engine, now=datetime(2026, 8, 3, tzinfo=timezone.utc))
    coverage = next(item for item in report["requirements"] if item["id"] == "cross_asset_total_return_coverage")
    integrity = next(item for item in report["requirements"] if item["id"] == "close_tr_integrity")

    assert coverage["status"] == "fail"
    assert integrity["status"] == "fail"
    assert "target_close_tr_rows_stale_future_or_undated" in integrity["blockers"]


def test_incomplete_cost_schema_unexpected_pairs_and_first_returns_fail_structurally():
    incomplete = _engine()
    with incomplete.begin() as conn:
        conn.execute(text("ALTER TABLE fund_cost_assumptions RENAME TO old_costs"))
        conn.execute(text("CREATE TABLE fund_cost_assumptions (asof_date TEXT)"))
    incomplete_report = _audit(incomplete)
    incomplete_cost = next(item for item in incomplete_report["requirements"] if item["id"] == "cost_and_tax_inputs")
    assert incomplete_cost["status"] == "fail"

    engine = _engine()
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO fund_cost_assumptions VALUES ('test_owner','unknown_sleeve','unknown_component','2026-08-01',0.0,'fraction','fixture','v1',:hash,'deduct_once','validated')"),
            {"hash": "e" * 64},
        )
        first_date = conn.execute(text("SELECT MIN(date) FROM fund_performance_ledger")).scalar_one()
        conn.execute(
            text("UPDATE fund_performance_ledger SET twr=10.0, mwr=10.0, benchmark_return=10.0 WHERE date=:date"),
            {"date": first_date},
        )

    report = _audit(engine)
    cost_tax = next(item for item in report["requirements"] if item["id"] == "cost_and_tax_inputs")
    ledger = next(item for item in report["requirements"] if item["id"] == "canonical_ledger_and_performance_measurement")
    assert "unexpected_cost_pair:unknown_sleeve:unknown_component" in cost_tax["blockers"]
    assert ledger["evidence"]["semantic_validation_passed"] is False


def test_missing_user_identity_fails_account_comparability_without_leaking_ids():
    report = _audit(_engine(), "contact@example.com")
    account = next(item for item in report["requirements"] if item["id"] == "starting_account_comparability")

    assert account["status"] == "fail"
    assert account["evidence"] == {"owner_profile_lookup_matches": False}


def test_email_override_cannot_rebind_measurement_to_another_account():
    report = _audit(_engine(), "contact@example.com")
    account = next(item for item in report["requirements"] if item["id"] == "starting_account_comparability")

    assert account["status"] == "fail"
    assert account["blockers"] == ["starting_account_lookup_not_bound_to_owner_profile"]


def test_missing_measurement_contract_fails_closed():
    report = audit_fund_data_foundation(_engine(), "contact@example.com")

    contract = next(item for item in report["requirements"] if item["id"] == "owner_bound_measurement_contract")
    assert contract["status"] == "fail"
    assert contract["blockers"] == ["owner_bound_measurement_contract_missing"]
    assert report["summary"]["downstream_gates_allowed"] is False


def test_signed_account_truth_supplies_lot_and_transaction_evidence_without_db_mutation():
    engine = _engine()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM portfolio_lots"))
        conn.execute(text("DELETE FROM portfolio_transactions"))
    account_truth = {
        "artifact": {"owner_profile_id": "test_owner"},
        "stage_assessment": {
            "status": "passed_owner_signed",
            "complete": True,
            "signed_reconciliation": True,
        },
        "account_reconciliation": {"statement_end_date": "2026-08-03"},
        "coverage": {
            "tax_lots": {"status": "open_lots_and_realized_results_reconciled"},
            "transactions": {
                "status": "canonical_ledger_position_roll_reconciled_from_archive_close"
            },
        },
        "blockers": [],
        "controls": {"capital_deployment_authorized": False, "orders_created": False},
    }
    owner, measurement = _accepted_profiles()

    report = audit_fund_data_foundation(
        engine,
        "contact@example.com",
        owner_profile=owner,
        measurement_profile=measurement,
        account_truth=account_truth,
        account_truth_sha256="a" * 64,
    )
    account = next(
        item for item in report["requirements"]
        if item["id"] == "starting_account_comparability"
    )

    assert account["status"] == "pass"
    assert account["evidence"]["signed_account_truth"]["valid"] is True
    assert "starting_account_transaction_history_missing_or_empty" not in account["blockers"]


@pytest.mark.parametrize("mutation", ["owner_mismatch", "deployment_authorized"])
def test_signed_account_truth_rejects_unsafe_or_wrong_owner_input(mutation):
    account_truth = {
        "artifact": {"owner_profile_id": "test_owner"},
        "stage_assessment": {
            "status": "passed_owner_signed",
            "complete": True,
            "signed_reconciliation": True,
        },
        "coverage": {
            "tax_lots": {"status": "open_lots_and_realized_results_reconciled"},
            "transactions": {
                "status": "canonical_ledger_position_roll_reconciled_from_archive_close"
            },
        },
        "blockers": [],
        "controls": {"capital_deployment_authorized": False, "orders_created": False},
    }
    owner, _measurement = _accepted_profiles()
    if mutation == "owner_mismatch":
        account_truth["artifact"]["owner_profile_id"] = "another_owner"
    else:
        account_truth["controls"]["capital_deployment_authorized"] = True

    assert _signed_account_truth_valid(account_truth, "a" * 64, owner) is False
