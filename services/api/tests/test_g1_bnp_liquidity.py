from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.fund_policy.g1_bnp_liquidity import classify_observation, load_registry


ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_bnp_managed_futures.json"


def _observation():
    return {
        "quote": {"bid": 9.99, "ask": 10.01, "received_at": "2026-08-19T14:25:01+02:00"},
        "depth": [
            {
                "side": side, "position": position,
                "price": (9.99 - position * 0.01) if side == "bid" else (10.01 + position * 0.01),
                "size": 100.0,
            }
            for side in ("bid", "ask") for position in range(5)
        ],
        "errors": [],
    }


def _controls():
    return {
        "request_counts": {
            "contract_details": 1, "tick_by_tick_bid_ask": 1, "market_depth": 1,
            "account_portfolio": 0, "orders_executions": 0,
        },
        "restricted_request_surface_observed": True,
        "orders_or_executions_requested": False,
        "account_order_methods_exposed_by_adapter": False,
    }


def test_registry_freezes_research_only_exact_candidate():
    registry = load_registry(REGISTRY)
    assert registry["instrument"]["con_id"] == 895175677
    assert registry["sampling"]["full_complete_sessions"] == 20
    assert registry["authority"]["orders"] is False


def test_complete_observation_is_eligible():
    result = classify_observation(
        load_registry(REGISTRY), _observation(), _controls(),
        now=datetime.fromisoformat("2026-08-19T14:25:05+02:00"),
    )
    assert result["status"] == "eligible"
    assert result["relative_spread_bps"] == pytest.approx(20)


def test_partial_book_and_request_error_are_retained_as_invalid():
    observation = _observation()
    observation["depth"].pop()
    observation["errors"] = [{"code": "collection_timeout"}]
    result = classify_observation(
        load_registry(REGISTRY), observation, _controls(),
        now=datetime.fromisoformat("2026-08-19T14:25:05+02:00"),
    )
    assert result["status"] == "invalid"
    assert "ask_depth_incomplete" in result["blockers"]
    assert "request_errors" in result["blockers"]


def test_outside_window_and_action_surface_fail_closed():
    controls = _controls()
    controls["request_counts"]["orders_executions"] = 1
    result = classify_observation(
        load_registry(REGISTRY), _observation(), controls,
        now=datetime.fromisoformat("2026-08-19T15:00:00+02:00"),
    )
    assert result["status"] == "invalid"
    assert "outside_frozen_window" in result["blockers"]
    assert "restricted_request_counts_differ" in result["blockers"]
