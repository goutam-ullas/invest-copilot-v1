from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.fund_policy.execution_evidence import (
    build_execution_observation,
    write_private_observation,
)
from app.fund_policy.execution_evidence_schedule import (
    _expected_instrument,
    _expected_lineage,
    load_execution_evidence_schedule,
)
from app.fund_policy.strategic_d3_execution import (
    analyze_private_observation,
    commission_eur,
    planned_notionals,
)


OWNER = "pilot_project_owner_personal_fund"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _config(tmp_path: Path):
    root = _repo_root()
    config = load_execution_evidence_schedule(
        root / "services/api/config/fund_execution_evidence/pilot_project_owner_personal_fund_d3.json",
        owner_profile_id=OWNER,
        repo_root=root,
    )
    return type(config)(**{**config.__dict__, "private_observation_root": tmp_path})


def _gateway(config) -> dict:
    owner = config.registry_lineage["gateway_attestation"]
    evidence = next(
        item for item in config.registry_lineage["evidence"]
        if item["role"] == "gateway_owner_attestation"
    )
    return {
        "owner_profile_id": OWNER,
        "host": owner["host"],
        "port": owner["port"],
        "client_id": owner["approved_client_ids"][0],
        "platform": owner["platform"],
        "mode": owner["mode"],
        "read_only_enabled": True,
        "attested_at": owner["attested_at"],
        "evidence_reference": evidence["reference"],
        "evidence_sha256": evidence["sha256"],
    }


def _write_observation(
    tmp_path: Path,
    *,
    quote_age_seconds: float = 1,
    component_span_seconds: float = 0,
):
    config = _config(tmp_path)
    entry = config.roster[0]
    opened = datetime.fromisoformat("2026-08-17T09:00:00+02:00")
    closed = datetime.fromisoformat("2026-08-17T17:00:00+02:00")
    target = datetime.fromisoformat("2026-08-17T13:00:00+02:00")
    depth_received = target + timedelta(seconds=component_span_seconds)
    depth = []
    for position in range(5):
        depth.extend(({
            "side": "bid", "position": position,
            "price": 99.9 - position * 0.1, "size": 100,
            "market_maker": None, "is_smart_depth": False,
            "received_at": depth_received.isoformat(),
        }, {
            "side": "ask", "position": position,
            "price": 100.1 + position * 0.1, "size": 100,
            "market_maker": None, "is_smart_depth": False,
            "received_at": depth_received.isoformat(),
        }))
    lineage = {
        **_expected_lineage(config, _gateway(config), entry),
        "adapter_controls": {
            "request_counts": {
                "contract_details": 1, "tick_by_tick_bid_ask": 1,
                "market_depth": 1, "account_portfolio": 0,
                "orders_executions": 0,
            },
            "handshake_managed_account_callbacks_discarded": 1,
            "unsolicited_account_or_order_callbacks_discarded": 0,
            "global_ibkr_errors_observed": 0,
            "restricted_request_surface_observed": True,
            "account_order_methods_exposed_by_adapter": False,
            "orders_or_executions_requested": False,
        },
    }
    payload = build_execution_observation(
        owner_profile_id=OWNER,
        instrument=_expected_instrument(config, entry),
        venue_scope="PRIMARY",
        sample_label="session_50",
        session_open=opened,
        session_close=closed,
        collected_at=target,
        quote={
            "exchange_at": (target - timedelta(seconds=quote_age_seconds)).isoformat(),
            "received_at": target.isoformat(),
            "bid": 99.9, "ask": 100.1, "bid_size": 100, "ask_size": 100,
        },
        depth=depth,
        depth_rows_requested=5,
        request_errors=[],
        connection_events=[{"code": 2104, "message": "farm OK"}],
        lineage=lineage,
    )
    path, _digest = write_private_observation(tmp_path, payload)
    return config, path


def test_planned_notionals_scale_conservative_full_nav():
    result = planned_notionals(
        304_396.29, {"equity": 1.0, "cash": 0.30},
        additive_notionals_eur={"cash": 3_036.01},
    )
    assert result["equity"] == pytest.approx([76_099.0725, 152_198.145, 304_396.29])
    assert result["cash"][-1] == pytest.approx(94_354.897)


def test_commission_scenarios_apply_minimum_rate_and_cap():
    assert commission_eur(1_000, rate_bps=5, minimum_eur=3) == 3
    assert commission_eur(10_000, rate_bps=5, minimum_eur=3) == 5
    assert commission_eur(100_000, rate_bps=5, minimum_eur=1.25, maximum_eur=29) == 29


def test_authenticated_book_walk_separates_cost_and_unfilled_capacity(tmp_path):
    config, path = _write_observation(tmp_path)
    results = analyze_private_observation(
        config, path, target_notionals_eur=[20_000, 100_000],
    )
    buy = results[0]
    assert buy["visible_capacity_fraction"] == 1
    assert buy["half_spread_bps"] == pytest.approx(10)
    assert buy["book_impact_bps"] == pytest.approx(5)
    assert buy["total_visible_slippage_bps"] == pytest.approx(15)

    oversized = results[-1]
    assert oversized["visible_capacity_fraction"] == pytest.approx(0.5)
    assert oversized["unfilled_notional_at_mid_eur"] == pytest.approx(50_000)
    assert math.isfinite(oversized["book_impact_bps"])


@pytest.mark.parametrize(("quote_age", "component_span"), (
    (-3, 0),
    (1, 3),
))
def test_capacity_rejects_observation_that_fails_temporal_gate(
    tmp_path, quote_age, component_span,
):
    config, path = _write_observation(
        tmp_path,
        quote_age_seconds=quote_age,
        component_span_seconds=component_span,
    )
    with pytest.raises(ValueError, match="not eligible"):
        analyze_private_observation(config, path, target_notionals_eur=[1_000])


def test_capacity_accepts_unchanged_current_quote_state(tmp_path):
    config, path = _write_observation(
        tmp_path, quote_age_seconds=60, component_span_seconds=1,
    )
    assert analyze_private_observation(
        config, path, target_notionals_eur=[1_000],
    )


def test_capacity_rejects_manifest_or_observation_tampering(tmp_path):
    config, path = _write_observation(tmp_path)
    body = json.loads(path.read_text(encoding="utf-8"))
    body["depth"][1]["price"] = 100.15
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest binding"):
        analyze_private_observation(config, path, target_notionals_eur=[1_000])


def test_only_primary_direct_fixed_scenario_is_capacity_cost_eligible():
    root = _repo_root()
    payload = json.loads((
        root / "services/api/config/fund_transition/pilot_project_owner_personal_fund_d3.json"
    ).read_text(encoding="utf-8"))
    eligible = [
        (scenario_id, scenario)
        for scenario_id, scenario in payload["execution_scenarios"].items()
        if scenario["capacity_cost_eligible"]
    ]
    assert len(eligible) == 1
    scenario_id, scenario = eligible[0]
    assert scenario_id == "primary_book_direct_fixed"
    assert (scenario["book_venue_scope"], scenario["order_route"], scenario["pricing_plan"]) == (
        "PRIMARY", "DIRECT_PRIMARY", "FIXED",
    )
    assert (scenario["rate_bps"], scenario["minimum_eur"]) == (10.0, 4.0)
