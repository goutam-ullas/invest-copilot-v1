from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import d6_base_scenario_robustness as d6
from scripts import build_d6_base_scenario_contract as contract_publisher
from scripts import build_d6_base_scenario_result as result_publisher


pytestmark = pytest.mark.unit


def _points():
    weights = (
        (2/13, 12/65, 6/65, 4/65, 2/65, 31/65),
        (3/13, 18/65, 9/65, 6/65, 3/65, 14/65),
        (23/60, 7/30, 7/60, 1/10, 1/20, 7/60),
        (119/220, 39/220, 17/220, 17/220, 1/20, 17/220),
        (27/40, 17/120, 1/24, 1/20, 1/24, 1/20),
        (31/40, 13/120, 1/120, 1/20, 1/120, 1/20),
        (13/15, 1/15, 0.0, 1/30, 0.0, 1/30),
    )
    return [
        {"point_id": point, "weights": dict(zip(d6.SLEEVES, row, strict=True))}
        for point, row in zip(d6.POINT_IDS, weights, strict=True)
    ]


def _composition_hash(points):
    return hashlib.sha256(d6.canonical_bytes(points)).hexdigest()


def _contract():
    assert _composition_hash(_points()) == d6.FRONTIER_COMPOSITION_SHA256
    return d6.build_contract()


def test_contract_has_exact_cube_and_no_investment_authority():
    contract = _contract()
    d6.validate_contract(contract)
    assert contract["scenario_order"] == list(d6.SCENARIO_IDS)
    assert contract["assumption_count"] == 144
    assert contract["assumption_pack_sha256"] == d6.ASSUMPTION_PACK_SHA256
    assert contract["joint_case_semantics"] == "JOINT_VECTOR_NO_MARGINAL_RECOMBINATION"
    assert all(item["horizon_months"] == 12 for item in contract["scenarios"])
    assert not any(contract["authority"].values())


def test_each_assumption_has_explicit_judgment_metadata_and_ordered_returns():
    for scenario in _contract()["scenarios"]:
        by_sleeve = {sleeve: [] for sleeve in d6.SLEEVES}
        for case in scenario["cases"]:
            for sleeve, cell in case["sleeve_assumptions"].items():
                assert cell["assumption_basis"] == "RESEARCH_JUDGMENT"
                assert cell["author"] == "Codex research"
                assert cell["rationale"]
                by_sleeve[sleeve].append(cell["return"])
        assert all(values == sorted(values) for values in by_sleeve.values())


def test_stagflation_point_has_joint_negative_equity_and_nominal_bonds():
    scenario = next(
        item for item in _contract()["scenarios"]
        if item["scenario_id"] == "stagflation_positive_stock_bond_correlation"
    )
    point = scenario["cases"][1]["sleeve_assumptions"]
    assert point["global_equity"]["return"] < 0
    assert point["nominal_bonds"]["return"] < 0


def test_evaluation_produces_exact_rows_and_contributions_without_aggregation():
    result = d6.evaluate(_contract(), _points(), v7_source_sha256=d6.V7_SOURCE_SHA256)
    assert result["portfolio_row_count"] == 168
    assert result["contribution_cell_count"] == 1008
    assert result["cross_scenario_aggregation"] is None
    assert not any(result["authority"].values())
    assert all(
        case["contributions_reconcile"]
        for point in result["points"]
        for scenario in point["scenario_results"]
        for case in scenario["cases"]
    )


def test_permuted_points_produce_identical_canonical_output():
    forward = d6.evaluate(_contract(), _points(), v7_source_sha256=d6.V7_SOURCE_SHA256)
    reverse = d6.evaluate(_contract(), list(reversed(_points())), v7_source_sha256=d6.V7_SOURCE_SHA256)
    assert forward == reverse


def test_contract_and_result_survive_canonical_json_round_trip():
    contract = json.loads(d6.canonical_bytes(_contract()))
    d6.validate_contract(contract)
    result = d6.evaluate(contract, _points(), v7_source_sha256=d6.V7_SOURCE_SHA256)
    parsed_result = json.loads(d6.canonical_bytes(result))
    d6.validate_result(
        parsed_result, contract, _points(), v7_source_sha256=d6.V7_SOURCE_SHA256
    )


def test_one_hot_arithmetic_is_exact():
    contract = _contract()
    point_return = contract["scenarios"][0]["cases"][1]["sleeve_assumptions"]["global_equity"]["return"]
    weights = {sleeve: 0.0 for sleeve in d6.SLEEVES}
    weights["global_equity"] = 1.0
    contributions, result = d6._weighted_case(
        weights, contract["scenarios"][0]["cases"][1]["sleeve_assumptions"]
    )
    assert result == point_return
    assert contributions["global_equity"] == point_return
    assert sum(value != 0 for value in contributions.values()) == 1


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda c: c["scenario_order"].reverse(), "identity differs"),
        (lambda c: c["scenarios"][0]["cases"][0]["sleeve_assumptions"]["cash"].update({"return": 0.5}), "return order"),
        (lambda c: c["scenarios"][0]["cases"][0]["sleeve_assumptions"]["cash"].update({"return": True}), "finite numeric"),
        (lambda c: c["scenarios"][0]["cases"][0]["sleeve_assumptions"]["cash"].update({"return": -1.0}), "exact assumption pack"),
        (lambda c: c["scenarios"][0]["cases"][0]["sleeve_assumptions"]["cash"].update(probability=0.2), "assumption schema"),
        (lambda c: c["authority"].update(allocation=True), "identity differs"),
        (lambda c: c["scenarios"][-1].update(horizon_months=120), "convention differs"),
    ],
)
def test_contract_mutations_fail_closed(mutate, match):
    contract = copy.deepcopy(_contract())
    mutate(contract)
    with pytest.raises(ValueError, match=match):
        d6.validate_contract(contract)


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda p: p.pop(), "point set"),
        (lambda p: p[0]["weights"].update(cash=-0.1, global_equity=0.8), "weights differ"),
        (lambda p: p[0]["weights"].pop("gold"), "sleeve set"),
        (lambda p: p[0]["weights"].update(global_equity=p[0]["weights"]["global_equity"] + 1e-8, cash=p[0]["weights"]["cash"] - 1e-8), "composition binding"),
    ],
)
def test_frontier_mutations_fail_closed(mutate, match):
    points = _points()
    mutate(points)
    with pytest.raises(ValueError, match=match):
        d6.evaluate(_contract(), points, v7_source_sha256=d6.V7_SOURCE_SHA256)


def test_wrong_v7_source_hash_fails_closed():
    with pytest.raises(ValueError, match="V7 source binding"):
        d6.evaluate(_contract(), _points(), v7_source_sha256="0" * 64)


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda r: r.update(portfolio_row_count=167), "counts differ"),
        (lambda r: r["authority"].update(allocation=True), "identity differs"),
        (lambda r: r.update(probabilities=[0.5]), "schema differs"),
        (lambda r: r["points"][0]["scenario_results"][0]["cases"][0].update(portfolio_return=0.9), "portfolio return differs"),
        (lambda r: r["points"][0]["scenario_results"][0]["cases"][0]["sleeve_contributions"].update(global_equity=0.9), "contribution differs"),
    ],
)
def test_result_tampering_fails_closed(mutate, match):
    contract = _contract()
    points = _points()
    result = d6.evaluate(contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)
    mutate(result)
    with pytest.raises(ValueError, match=match):
        d6.validate_result(result, contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)


def test_sub_tolerance_contribution_tampering_fails_closed():
    contract = _contract()
    points = _points()
    result = d6.evaluate(contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)
    case = result["points"][0]["scenario_results"][0]["cases"][0]
    case["sleeve_contributions"]["global_equity"] += 1e-12
    case["contributions_reconcile"] = True
    with pytest.raises(ValueError, match="contribution differs"):
        d6.validate_result(result, contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)


def test_reconciliation_flag_cannot_replace_arithmetic_reconciliation():
    contract = _contract()
    points = _points()
    result = d6.evaluate(contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)
    case = result["points"][0]["scenario_results"][0]["cases"][0]
    case["portfolio_return"] += 1e-12
    case["contributions_reconcile"] = True
    with pytest.raises(ValueError, match="portfolio return differs"):
        d6.validate_result(result, contract, points, v7_source_sha256=d6.V7_SOURCE_SHA256)


@pytest.mark.parametrize("publisher", [contract_publisher, result_publisher])
def test_publish_pair_is_immutable_and_idempotent(tmp_path, monkeypatch, publisher):
    output = tmp_path / "result.json"
    memo = tmp_path / "result.md"
    monkeypatch.setattr(publisher, "OUTPUT", output)
    monkeypatch.setattr(publisher, "MEMO", memo)

    assert publisher._publish_pair(b"exact-json", b"exact-memo") == "PUBLISHED_NEW"
    assert publisher._publish_pair(b"exact-json", b"exact-memo") == "ALREADY_IDENTICAL"
    with pytest.raises(FileExistsError, match="already exists or is partial"):
        publisher._publish_pair(b"changed-json", b"exact-memo")

    memo.unlink()
    with pytest.raises(FileExistsError, match="already exists or is partial"):
        publisher._publish_pair(b"exact-json", b"exact-memo")


def test_checked_in_publishers_reproduce_identical_bytes(capsys):
    contract_publisher.main()
    contract_receipt = json.loads(capsys.readouterr().out)
    result_publisher.main()
    result_receipt = json.loads(capsys.readouterr().out)
    assert contract_receipt["publication_status"] == "ALREADY_IDENTICAL"
    assert result_receipt["publication_status"] == "ALREADY_IDENTICAL"
    assert contract_receipt["contract_sha256"] == result_publisher.CONTRACT_SHA256
    assert result_receipt["result_sha256"] == hashlib.sha256(result_publisher.OUTPUT.read_bytes()).hexdigest()


def test_contract_publisher_rejects_wrong_v7_bytes(tmp_path, monkeypatch):
    altered = tmp_path / "v7.json"
    altered.write_bytes(b"{}")
    monkeypatch.setattr(contract_publisher, "V7", altered)
    with pytest.raises(ValueError, match="V7 source binding differs"):
        contract_publisher.main()


def test_result_publisher_rejects_wrong_contract_bytes(tmp_path, monkeypatch):
    altered = tmp_path / "contract.json"
    altered.write_bytes(b"{}")
    monkeypatch.setattr(result_publisher, "CONTRACT", altered)
    with pytest.raises(ValueError, match="result input binding differs"):
        result_publisher.main()
