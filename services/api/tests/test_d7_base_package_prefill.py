from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from app.fund_policy import d7_base_package_prefill as prefill
from scripts import build_d7_base_package_prefill as publisher


ROOT = Path(__file__).resolve().parents[3]


def _load(name: str):
    return json.loads((ROOT / "docs/fund" / name).read_text())


@pytest.fixture()
def inputs():
    return (
        _load("v9-frontier-convergence-kit-v1-2026-08-15.json"),
        _load("strategic-measurement-d7-source-package-receipt-v2-2026-08-15.json"),
        _load("strategic-measurement-d7-gross-benchmark-panel-receipt-v3-2026-08-15.json"),
    )


def test_prefill_preserves_all_v9_points_and_d6_evidence(inputs):
    v9, source, gross = inputs
    result = prefill.compose(v9, source, gross)
    assert result["base_frontier"]["points"] == v9["points"]
    assert result["prefill_counts"] == {
        "frontier_points": 7,
        "d6_portfolio_outcomes": 168,
        "d6_sleeve_contributions": 1008,
        "d3_available_point_records": 0,
        "selected_points": 0,
        "official_d7_available_metrics": 0,
    }
    assert not any(result["authority"].values())
    assert result["decision_state"]["risk_point_selected"] is False


def test_d3_cost_and_selected_policy_fields_are_explicitly_unavailable(inputs):
    result = prefill.compose(*inputs)
    metrics = {row["layer_id"]: row["metric"] for row in result["measurement_prefill"]["layers"]}
    assert metrics["L3"]["unavailable_reasons"] == ["d3_cost_evidence_incomplete"]
    assert metrics["L4"]["unavailable_reasons"] == ["policy_not_selected"]
    assert "d3_cost_evidence_incomplete" in result["measurement_prefill"]["context"]["unavailable_reasons"]
    assert all(metric["status"] == "unavailable" and "value" not in metric for metric in metrics.values())
    assert all(
        field["status"] == "unavailable" and "value" not in field
        for field in result["selected_policy_dependent_fields"].values()
    )


def test_public_gross_readiness_does_not_become_metric_admission(inputs):
    result = prefill.compose(*inputs)
    readiness = result["benchmark_source_readiness"]
    assert readiness["gross_series"] == inputs[2]["series"]
    assert readiness["metric_admission"] is False
    assert readiness["d3_costs_applied"] is False
    assert result["measurement_prefill"]["separation_controls"]["verified_available_metric_count"] == 0


def test_private_access_is_distinguished_from_v9_owner_value_propagation(inputs):
    result = prefill.compose(*inputs)
    provenance = result["data_access_and_provenance"]
    assert provenance["private_storage_or_files_queried_by_prefill"] is False
    assert provenance["private_origin_owner_values_propagated_from_v9"] is True
    assert provenance["propagated_v9_fields"] == ["tax_context", "convention_tax_disposition"]
    assert result["owner_economics_context"]["tax_context"] == inputs[0]["tax_context"]


def test_tax_context_is_preserved_as_context_not_scoreboard_value(inputs):
    result = prefill.compose(*inputs)
    assert result["owner_economics_context"]["tax_context"] == inputs[0]["tax_context"]
    assert result["owner_economics_context"]["status"] == "ADMITTED_RESEARCH_CONTEXT_NOT_D7_SCOREBOARD_METRIC"
    sensitivities = result["measurement_prefill"]["owner_sensitivities"]
    assert all(metric["status"] == "unavailable" and "value" not in metric for metric in sensitivities)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda v9, source, gross: v9["authority"].update(selection=True), "V9 authority"),
        (lambda v9, source, gross: v9["points"][0].update(selection_status="SELECTED"), "selection"),
        (lambda v9, source, gross: v9["points"][0]["transition_and_instrument"].update(status="AVAILABLE"), "D3 status"),
        (lambda v9, source, gross: v9["scenario_evidence_boundary"].update(probabilities={"x": 1.0}), "probabilities"),
        (lambda v9, source, gross: gross["authority"].update(metric_admission=True), "gross authority"),
        (lambda v9, source, gross: source.update(status="METRIC_ADMITTED"), "source receipt status"),
    ],
)
def test_prefill_fails_closed_on_authority_or_evidence_drift(inputs, mutate, message):
    values = copy.deepcopy(inputs)
    mutate(*values)
    with pytest.raises(prefill.D7BasePackagePrefillError, match=message):
        prefill.compose(*values)


@pytest.mark.parametrize(
    ("artifact_index", "mutation"),
    [
        (0, "missing"),
        (0, "extra"),
        (1, "missing"),
        (1, "extra"),
        (2, "missing"),
        (2, "extra"),
    ],
)
def test_prefill_rejects_incomplete_or_extra_authority_keys(inputs, artifact_index, mutation):
    values = copy.deepcopy(inputs)
    authority = values[artifact_index]["authority"]
    if mutation == "missing":
        authority.pop(next(iter(authority)))
    else:
        authority["unexpected_authority"] = False
    with pytest.raises(prefill.D7BasePackagePrefillError, match="authority key set differs"):
        prefill.compose(*values)


def test_publisher_is_deterministic_and_immutable(tmp_path, monkeypatch, capsys):
    output = tmp_path / "prefill.json"
    memo = tmp_path / "prefill.md"
    monkeypatch.setattr(publisher, "OUTPUT_JSON", output)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo)
    publisher.main()
    first = output.read_bytes(), memo.read_bytes()
    assert json.loads(capsys.readouterr().out)["publication_status"] == ["PUBLISHED_NEW", "PUBLISHED_NEW"]
    publisher.main()
    assert json.loads(capsys.readouterr().out)["publication_status"] == ["ALREADY_IDENTICAL", "ALREADY_IDENTICAL"]
    assert (output.read_bytes(), memo.read_bytes()) == first
    assert json.loads(first[0])["prefill_counts"]["official_d7_available_metrics"] == 0
    receipt = json.loads(first[0])["implementation_receipt"]
    assert receipt["mechanism"] == "NON_RECURSIVE_OUTPUT_BINDING"
    assert set(receipt["files"]) == {
        "d7_base_package_prefill",
        "build_d7_base_package_prefill",
        "test_d7_base_package_prefill",
    }
    for binding in receipt["files"].values():
        raw = (ROOT / binding["path"]).read_bytes()
        assert binding["sha256"] == hashlib.sha256(raw).hexdigest()


def test_publisher_rolls_back_both_outputs_when_second_replace_fails(tmp_path, monkeypatch):
    output = tmp_path / "prefill.json"
    memo = tmp_path / "prefill.md"
    output.write_bytes(b"old json\n")
    memo.write_bytes(b"old memo\n")
    monkeypatch.setattr(publisher, "OUTPUT_JSON", output)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo)
    original_replace = publisher.os.replace
    calls = 0

    def fail_second_replace(source, target):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("injected second replacement failure")
        original_replace(source, target)

    monkeypatch.setattr(publisher.os, "replace", fail_second_replace)
    with pytest.raises(OSError, match="injected second replacement failure"):
        publisher.main()
    assert output.read_bytes() == b"old json\n"
    assert memo.read_bytes() == b"old memo\n"


def test_publisher_pair_preflight_failure_replaces_neither_output(tmp_path, monkeypatch):
    output = tmp_path / "prefill.json"
    memo = tmp_path / "prefill.md"
    output.write_bytes(b"old json\n")
    memo.mkdir()
    monkeypatch.setattr(publisher, "OUTPUT_JSON", output)
    monkeypatch.setattr(publisher, "OUTPUT_MEMO", memo)
    with pytest.raises(ValueError, match="output preflight failed"):
        publisher.main()
    assert output.read_bytes() == b"old json\n"
    assert memo.is_dir()


def test_publisher_rejects_source_hash_drift(tmp_path, monkeypatch):
    changed = tmp_path / "v9.json"
    changed.write_text("{}")
    expected = publisher.SOURCE_HASHES[publisher.V9]
    altered_bindings = {
        (changed if path == publisher.V9 else path): value
        for path, value in publisher.SOURCE_HASHES.items()
    }
    monkeypatch.setattr(publisher, "V9", changed)
    monkeypatch.setattr(publisher, "SOURCE_HASHES", altered_bindings)
    assert altered_bindings[changed] == expected
    with pytest.raises(ValueError, match="source binding differs"):
        publisher.main()
