from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os

import pytest

from app.fund_policy import active_joint_inference_v2 as joint
from app.fund_policy import active_overlay_executor_v2 as executor
from app.fund_policy import active_return_lineage_v1 as lineage
from app.fund_policy import hybrid_foundation_manifest_v4_review as review
from app.fund_policy import pareto_owner_options_v2 as pareto


def _payload():
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _month_ends(count: int) -> list[date]:
    values = []
    year, month = 2014, 1
    for _ in range(count):
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        values.append(date(next_year, next_month, 1) - timedelta(days=1))
        year, month = next_year, next_month
    return values


def _sealed_family():
    observations = []
    months = _month_ends(132)
    for index, month_end in enumerate(months):
        wave = 0.013 if index % 2 == 0 else -0.010
        returns = {
            "global_public_equity": wave + 0.003,
            "eur_high_quality_nominal_bonds": -wave * 0.35 + 0.001,
            "global_inflation_linked_bonds_eur_hedged": wave * 0.45,
            "gold": -wave * 0.70,
            "broad_commodities": wave * 0.90,
            "eur_cash_and_short_sovereigns": 0.0005,
        }
        completed = datetime(month_end.year, month_end.month, month_end.day, 20, tzinfo=timezone.utc)
        observations.append(executor.MonthlyInput(month_end, completed, completed + timedelta(hours=1), returns))
    adjustments = [
        lineage.AdjustmentInput(
            month_end,
            0.20,
            0.001,
            lineage.FOLD_IDS[min(4, (5 * index) // 120)],
            lineage.REGIME_IDS[index % 4],
        )
        for index, month_end in enumerate(months[12:])
    ]
    return lineage.build_sealed_family(observations, adjustments)


def _arbitrary_metrics(value: float) -> dict[str, dict[str, float]]:
    return {
        metric: {"lower": value, "upper": value + 0.001}
        for metric in pareto.METRIC_ORDER
    }


def test_exact_review_rejects_owner_consideration_and_preserves_all_authority():
    assert review.load_and_validate() == {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 2,
        "P2_findings": 3,
        **review.PRESERVED_AUTHORITY,
    }
    assert all(value is False for value in _payload()["preserved_authority"].values())


def test_review_rechecks_manifest_validator_tests_checklist_and_all_25_files():
    payload = _payload()
    assert len(payload["reviewed_foundation"]) == 4
    assert len(payload["bound_packages"]) == 25
    for binding in (*payload["reviewed_foundation"].values(), *payload["bound_packages"].values()):
        raw = (review.REPO_ROOT / binding["path"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == binding["sha256"]


def test_self_consistently_resealed_caller_return_reaches_joint_kernel(monkeypatch):
    family = _sealed_family()
    artifact = family[0]
    row = artifact.rows[0]
    forged_return = row.active_return + 0.25
    object.__setattr__(row, "active_return", forged_return)
    object.__setattr__(
        row,
        "row_lineage_sha256",
        lineage._sha({key: value for key, value in row.__dict__.items() if key != "row_lineage_sha256"}),
    )
    object.__setattr__(artifact, "lineage_sha256", lineage._sha(lineage._lineage_payload(artifact)))

    lineage.validate_sealed_trial(artifact)
    captured = {}

    def fake_execute(trials):
        captured["first_active_return"] = trials[0].active_returns[0]
        return {"status": "family_invalid_no_inference", "capital_authority_granted": False}

    monkeypatch.setattr(joint.kernel, "execute_synthetic", fake_execute)
    joint.execute_sealed_family(family)
    assert captured["first_active_return"] == forged_return


def test_caller_can_mint_arbitrary_metrics_and_dispositions_into_owner_options():
    candidates = []
    for index, identity in enumerate(pareto.CANDIDATE_LEDGER):
        metrics = _arbitrary_metrics(index / 1000)
        candidate = {
            **identity,
            "metrics": metrics,
            "feasibility_disposition": "feasible",
            "joint_admission_disposition": (
                "admitted" if identity["candidate_kind"] == "trend_active" else "not_applicable"
            ),
            "metric_lineage_sha256": pareto.seal_metric_lineage(
                candidate_id=identity["candidate_id"],
                candidate_kind=identity["candidate_kind"],
                anchor_id=identity["anchor_id"],
                metrics=metrics,
            ),
        }
        candidates.append(candidate)

    result = pareto.build_pareto_owner_options(candidates)
    assert result["eligible_candidate_count"] == 15
    assert result["options"]
    assert all(row["pareto_eligible"] for row in result["candidate_ledger"])


def test_recursive_review_scanner_detects_nested_or_aliased_true_grants():
    payload = {
        "outer": [
            {"authority": {"real_outcome_access_authorized": True}},
            {"capital_authority": True},
            {"synthetic_execution_authorized": True},
        ]
    }
    assert tuple(review.iter_true_grants(payload)) == (
        "outer.0.authority.real_outcome_access_authorized",
        "outer.1.capital_authority",
        "outer.2.synthetic_execution_authorized",
    )


def test_future_gate_remediation_is_one_combined_unhashed_evidence_name_contract():
    payload = _payload()
    manifest = json.loads(
        (review.REPO_ROOT / payload["reviewed_foundation"]["manifest"]["path"]).read_text(encoding="ascii")
    )
    gate_bindings = [key for key in manifest["packages"] if key.startswith("dormant_gates_artifact")]
    assert gate_bindings == ["dormant_gates_artifact"]
    gates = json.loads(
        (review.REPO_ROOT / manifest["packages"]["dormant_gates_artifact"]["path"]).read_text(encoding="ascii")
    )["gates"]
    assert len(gates) == 3
    assert all(all(isinstance(item, str) for item in gate["required_evidence"]) for gate in gates.values())
    assert all("required_evidence_bindings" not in gate for gate in gates.values())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p["preserved_authority"].update(owner_consideration_authorized=True),
        lambda p: p["preserved_authority"].update(real_outcome_access_authorized=True),
        lambda p: p["preserved_authority"].update(real_prior_access_authorized=True),
        lambda p: p["preserved_authority"].update(real_optimizer_execution_authorized=True),
        lambda p: p["preserved_authority"].update(policy_weights_approved=True),
        lambda p: p["preserved_authority"].update(active_overlay_approved=True),
        lambda p: p["preserved_authority"].update(instrument_selection_authorized=True),
        lambda p: p["preserved_authority"].update(allocation_authorized=True),
        lambda p: p["preserved_authority"].update(capital_deployment_authorized=True),
        lambda p: p["preserved_authority"].update(orders_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
        lambda p: p["verdict"].update(exact_foundation_accepted_for_owner_consideration=True),
        lambda p: p["verdict"].update(all_five_v3_P1_remediations_closed=True),
        lambda p: p["v3_P1_remediation_disposition"].update(candidate_identity_and_return_lineage="closed"),
    ],
)
def test_review_semantics_reject_authority_or_P1_overstatement(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(review.HybridFoundationV4ReviewError):
        review.validate_review_semantics(payload)


def test_review_reader_rejects_duplicate_nonfinite_symlink_and_special_file(tmp_path):
    with pytest.raises(review.HybridFoundationV4ReviewError, match="duplicate"):
        review._strict_json(b'{"a":1,"a":2}')
    with pytest.raises(review.HybridFoundationV4ReviewError, match="non-finite"):
        review._strict_json(b'{"a":NaN}')
    target = tmp_path / "target.json"
    target.write_text("{}", encoding="ascii")
    (tmp_path / "link.json").symlink_to(target)
    with pytest.raises(OSError):
        review._read_beneath(tmp_path, "link.json")
    fifo = tmp_path / "input.fifo"
    os.mkfifo(fifo)
    with pytest.raises(review.HybridFoundationV4ReviewError, match="regular file"):
        review._read_beneath(tmp_path, "input.fifo")
