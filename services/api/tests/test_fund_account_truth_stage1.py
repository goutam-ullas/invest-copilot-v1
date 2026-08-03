"""Stage 1 account truth remains bounded by evidence and human reconciliation."""
from __future__ import annotations

import json

import pytest

from scripts.build_fund_account_truth_stage1 import build_stage1_account_truth

pytestmark = pytest.mark.unit


def _audit() -> dict:
    return {
        "audit": {
            "as_of": "2026-08-03T12:00:00+00:00",
            "email": "contact@example.com",
            "read_only": True,
        },
        "accounts": {
            "count": 1,
            "position_accounts": ["sensitive-account-id"],
            "broker_connections": [{"broker": "ibkr", "account_id": "sensitive-account-id"}],
        },
        "portfolio": {
            "positions_count": 2,
            "valuations": {
                "broker_snapshot": {"coverage_ratio": 1.0},
                "canonical": {"source": "market_price_daily", "status": "current", "net_value": 300.0},
            },
        },
        "evidence": {
            "lots": {"available": True, "scoped": True, "count": 2, "first_trade_date": "2025-01-01", "last_trade_date": "2026-01-01"},
            "realized_gains": {"available": True, "scoped": True, "count": 1},
            "transaction_tables": ["portfolio_transactions"],
            "transaction_counts": {"portfolio_transactions": 5},
            "market_price_marks": {
                "positions_covered": 2,
                "positions_total": 2,
                "coverage_ratio": 1.0,
                "symbols_missing": [],
                "symbols_stale": [],
                "oldest_mark": "2026-08-01",
                "latest_mark": "2026-08-01",
            },
            "gaps": ["cash_bonds_liabilities_and_tax_reserves_not_observable_from_position_snapshot"],
        },
    }


def test_stage1_report_fails_closed_and_does_not_infer_deployable_capital():
    report = build_stage1_account_truth(_audit())

    assert report["stage_assessment"]["status"] == "blocked_pending_reconciliation"
    assert report["stage_assessment"]["complete"] is False
    assert report["stage_assessment"]["signed_reconciliation"] is False
    assert report["coverage"]["positions"]["status"] == "observed_not_reconciled"
    assert report["coverage"]["cash"]["status"] == "not_observed"
    assert report["coverage"]["liabilities"]["status"] == "not_observed"
    assert report["coverage"]["deployable_capital"]["status"] == "not_determined"
    assert report["coverage"]["deployable_capital"]["evidence"]["amount"] is None
    assert report["coverage"]["deployable_capital"]["evidence"]["marked_positions_only"] == 300.0
    assert report["controls"]["capital_deployment_authorized"] is False


def test_stage1_report_summarizes_without_raw_records_or_credentials():
    report = build_stage1_account_truth(_audit())
    rendered = json.dumps(report)

    assert "sensitive-account-id" not in rendered
    assert "position_accounts" not in rendered
    assert "top_positions" not in rendered
    assert report["controls"]["credentials_included"] is False
    assert report["controls"]["raw_account_records_included"] is False


def test_unscoped_or_empty_ledgers_are_explicit_blockers():
    audit = _audit()
    audit["evidence"]["transaction_counts"] = {"portfolio_transactions": -1}
    audit["evidence"]["lots"] = {"available": True, "scoped": False, "count": None}
    audit["evidence"]["realized_gains"] = {"available": False, "scoped": False, "count": None}

    report = build_stage1_account_truth(audit)

    assert "transaction_ledger_not_safely_scoped" in report["coverage"]["transactions"]["blockers"]
    assert "tax_lots_not_safely_scoped" in report["coverage"]["tax_lots"]["blockers"]
    assert "realized_gain_history_missing_or_empty" in report["coverage"]["tax_lots"]["blockers"]
