from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.fund_policy import v9_frontier_decision_kit as v9
from scripts import build_v9_frontier_decision_kit as publisher


ROOT = Path(__file__).resolve().parents[3]


def _load(name: str):
    return json.loads((ROOT / "docs/fund" / name).read_text())


@pytest.fixture()
def inputs():
    return (
        _load("v7-frontier-convergence-kit-v1-2026-08-15.json"),
        _load("d6-base-scenario-robustness-result-v1-2026-08-15.json"),
    )


def test_compose_integrates_every_scenario_without_selection(inputs):
    result = v9.compose(*inputs)
    assert result["artifact"] == "v9_frontier_convergence_kit"
    assert result["status"] == "PROVISIONAL_PENDING_D3_D7_AND_OWNER_DECISION"
    assert [point["point_id"] for point in result["points"]] == list(v9.POINT_IDS)
    assert all(len(point["scenario_robustness"]) == 8 for point in result["points"])
    assert all(
        [case["case_id"] for case in scenario["cases"]] == list(v9.CASE_IDS)
        for point in result["points"]
        for scenario in point["scenario_robustness"]
    )
    assert not any(result["authority"].values())
    assert result["optional_successor_sleeves"]["blocks_base_owner_decision"] is False
    assert len(result["remaining_before_owner_decision"]) == 3


def test_d3_remains_unavailable_and_no_probability_is_invented(inputs):
    result = v9.compose(*inputs)
    assert all(point["transition_and_instrument"]["status"] == "UNAVAILABLE_PENDING_D3" for point in result["points"])
    assert result["scenario_evidence_boundary"]["probabilities"] is None
    assert result["scenario_evidence_boundary"]["cross_scenario_aggregation"] is None
    assert result["scenario_evidence_boundary"]["tactical_weight_authority"] is False


def test_representative_values_and_contributions_are_preserved(inputs):
    result = v9.compose(*inputs)
    first = result["points"][0]["scenario_robustness"][0]["cases"][0]
    last = result["points"][-1]["scenario_robustness"][-1]["cases"][-1]
    assert first["portfolio_return"] == 0.015230769230769232
    assert first["sleeve_contributions"]["global_equity"] == 0.007692307692307693
    assert last["portfolio_return"] == 0.09566666666666666


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda base, d6: base["authority"].update(selection=True), "V7 authority differs"),
        (lambda base, d6: d6.update(cross_scenario_aggregation=0.1), "D6 aggregation differs"),
        (lambda base, d6: d6["points"][0]["weights"].update(cash=0.0), "D6 weights differ"),
        (lambda base, d6: d6["points"][0]["scenario_results"].reverse(), "D6 scenarios differ"),
        (lambda base, d6: d6["points"][0]["scenario_results"][0]["cases"].reverse(), "D6 cases differ"),
        (lambda base, d6: base.update(recommendation="R10"), "V7 schema differs"),
        (lambda base, d6: base["points"][0].update(selection_status="SELECTED"), "selection differs"),
        (lambda base, d6: base["points"][0]["transition_and_instrument"].update(status="AVAILABLE"), "D3 status differs"),
        (lambda base, d6: d6["points"][0]["scenario_results"][0].update(probability=0.5), "prohibited decision field"),
        (lambda base, d6: base["points"][0]["modern"].update(recommendation="R10"), "prohibited decision field"),
        (lambda base, d6: base["points"][0]["composition"].update(ranking=1), "prohibited decision field"),
        (lambda base, d6: base["points"][0]["transition_and_instrument"].update(selected_point="R10"), "prohibited decision field"),
        (lambda base, d6: d6["points"][0]["scenario_results"][0]["cases"][0]["sleeve_contributions"].update(probability=0.5), "prohibited decision field"),
    ],
)
def test_mutations_fail_closed(inputs, mutate, match):
    base, d6 = copy.deepcopy(inputs)
    mutate(base, d6)
    with pytest.raises(v9.V9FrontierDecisionKitError, match=match):
        v9.compose(base, d6)


def test_publisher_is_deterministic_and_immutable(tmp_path, monkeypatch, capsys):
    output, memo = tmp_path / "v9.json", tmp_path / "v9.md"
    monkeypatch.setattr(publisher, "OUTPUT_JSON", output)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo)
    publisher.main()
    first = output.read_bytes(), memo.read_bytes()
    assert json.loads(capsys.readouterr().out)["publication_status"] == "PUBLISHED_NEW"
    publisher.main()
    assert json.loads(capsys.readouterr().out)["publication_status"] == "ALREADY_IDENTICAL"
    assert (output.read_bytes(), memo.read_bytes()) == first
    assert b"## Base Scenario Robustness" in memo.read_bytes()
    output.write_bytes(b"changed")
    with pytest.raises(FileExistsError, match="already exists or is partial"):
        publisher.main()


def test_publisher_rejects_wrong_source_binding(tmp_path, monkeypatch):
    altered = tmp_path / "d6.json"
    altered.write_bytes(b"{}")
    monkeypatch.setattr(publisher, "D6", altered)
    with pytest.raises(ValueError, match="source binding differs"):
        publisher.main()


def test_pair_publication_removes_json_if_memo_write_fails(tmp_path, monkeypatch):
    output, memo = tmp_path / "v9.json", tmp_path / "v9.md"
    monkeypatch.setattr(publisher, "OUTPUT_JSON", output)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo)
    original_open = Path.open

    class PartialWriter:
        def __init__(self, path, *args, **kwargs):
            self.handle = original_open(path, *args, **kwargs)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            self.handle.close()

        def write(self, raw):
            self.handle.write(raw[:3])
            self.handle.flush()
            raise OSError("synthetic memo write failure")

    def fail_memo_open(path, *args, **kwargs):
        if path == memo:
            return PartialWriter(path, *args, **kwargs)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail_memo_open)
    with pytest.raises(OSError, match="synthetic memo write failure"):
        publisher._publish_pair(b"json", b"memo")
    assert not output.exists()
    assert not memo.exists()
