from __future__ import annotations

from pathlib import Path
from datetime import datetime

import pytest

from app.fund_policy.d5_qv_us_pair_execution import (
    load_registry, measure_snapshot, validate_collection_bundle,
)


ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_qv_us_pair.json"


def _marks(registry):
    return {
        role: {**identity, "bid": 99.9, "ask": 100.1, "received_at": f"2026-08-19T13:15:0{index}+02:00"}
        for index, (role, identity) in enumerate(registry["instruments"].items())
    }


def test_registry_is_exact_and_has_no_action_authority():
    registry = load_registry(REGISTRY)
    assert registry["sampling"]["full_complete_sessions"] == 20
    assert registry["sampling"]["backfill_allowed"] is False
    assert registry["authority"]["research_only"] is True


def test_snapshot_measures_weighted_spread_without_action_surface():
    registry = load_registry(REGISTRY)
    result = measure_snapshot(registry, _marks(registry))
    assert result["candidate_weighted_spread_bps"] == pytest.approx(20)
    assert result["incremental_spread_vs_spyi_bps"] == pytest.approx(0)
    assert result["orders_created"] is False


def test_snapshot_fails_closed_on_identity_or_missing_leg():
    registry = load_registry(REGISTRY)
    marks = _marks(registry)
    marks["US_VALUE"]["con_id"] = 1
    with pytest.raises(ValueError, match="identity"):
        measure_snapshot(registry, marks)
    marks = _marks(registry)
    del marks["SPYI"]
    with pytest.raises(ValueError, match="exact"):
        measure_snapshot(registry, marks)


def test_snapshot_enforces_frozen_forward_window_and_receipt_skew():
    registry = load_registry(REGISTRY)
    marks = _marks(registry)
    result = measure_snapshot(registry, marks, now=datetime.fromisoformat("2026-08-19T13:15:05+02:00"))
    assert result["orders_created"] is False
    with pytest.raises(ValueError, match="outside"):
        measure_snapshot(registry, marks, now=datetime.fromisoformat("2026-08-19T14:00:00+02:00"))
    marks["US_VALUE"]["received_at"] = "2026-08-19T13:15:30+02:00"
    with pytest.raises(ValueError, match="skew"):
        measure_snapshot(registry, marks, now=datetime.fromisoformat("2026-08-19T13:15:05+02:00"))


def _bundle(registry):
    marks = _marks(registry)
    return {
        role: {
            "quote": {key: marks[role][key] for key in ("bid", "ask", "received_at")},
            "depth": [
                {
                    "side": side,
                    "position": position,
                    "price": (99.9 - position * 0.1) if side == "bid" else (100.1 + position * 0.1),
                    "size": 100.0,
                }
                for side in ("bid", "ask") for position in range(5)
            ],
            "errors": [],
        }
        for role in registry["instruments"]
    }


def _controls():
    return {
        "request_counts": {
            "contract_details": 3, "tick_by_tick_bid_ask": 3, "market_depth": 3,
            "account_portfolio": 0, "orders_executions": 0,
        },
        "restricted_request_surface_observed": True,
        "orders_or_executions_requested": False,
        "account_order_methods_exposed_by_adapter": False,
    }


def test_collection_bundle_requires_clean_complete_depth_and_controls():
    registry = load_registry(REGISTRY)
    now = datetime.fromisoformat("2026-08-19T13:15:05+02:00")
    result = validate_collection_bundle(registry, _bundle(registry), _controls(), now=now)
    assert result["status"] == "eligible"
    assert result["measurement"]["candidate_weighted_spread_bps"] == pytest.approx(20)

    incomplete = _bundle(registry)
    incomplete["US_VALUE"]["depth"].pop()
    result = validate_collection_bundle(registry, incomplete, _controls(), now=now)
    assert result["status"] == "invalid"
    assert "US_VALUE:ask_depth_incomplete" in result["blockers"]


def test_collection_bundle_retains_request_and_top_of_book_failures():
    registry = load_registry(REGISTRY)
    now = datetime.fromisoformat("2026-08-19T13:15:05+02:00")
    broken = _bundle(registry)
    broken["SPYI"]["errors"] = [{"code": 1}]
    broken["US_QUALITY"]["depth"][0]["price"] = 99.8
    controls = _controls()
    controls["request_counts"]["market_depth"] = 2
    result = validate_collection_bundle(registry, broken, controls, now=now)
    assert result["status"] == "invalid"
    assert result["measurement"] is None
    assert "SPYI:request_errors" in result["blockers"]
    assert "US_QUALITY:bid_depth_top_differs" in result["blockers"]
    assert "restricted_request_counts_differ" in result["blockers"]
