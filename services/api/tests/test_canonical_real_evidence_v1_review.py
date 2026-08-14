from __future__ import annotations

import copy
import csv
import io
import json

import pytest

from app.fund_policy import canonical_real_evidence_v1_review as review


def _payload() -> dict:
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _private_raw(name: str) -> bytes:
    payload = _payload()
    return (review.REPO_ROOT / payload["private_files"][name]["path"]).read_bytes()


def _rewrite_csv(raw: bytes, mutate) -> bytes:
    reader = csv.DictReader(io.StringIO(raw.decode("ascii"), newline=""), strict=True)
    fieldnames = list(reader.fieldnames or [])
    rows = list(reader)
    mutate(rows)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("ascii")


def test_exact_review_accepts_only_a_later_lower_data_successor():
    assert review.load_validate_and_accept() == {
        "valid": True,
        "P0_findings": 0,
        "P1_findings": 0,
        "P2_findings": 4,
        "joint_return_count": 182,
        "five_fold_design_feasible": False,
        "accepted_for_later_code_controlled_lower_data_inference_successor": True,
        "existing_inference_runtime_authorized": False,
        "capital_or_trades_authorized": False,
    }


def test_review_binds_every_requested_public_identity():
    payload = _payload()
    assert set(payload["reviewed_public_files"]) == set(review.EXPECTED_PUBLIC_HASHES)
    assert {
        name: binding["sha256"] for name, binding in payload["reviewed_public_files"].items()
    } == review.EXPECTED_PUBLIC_HASHES


def test_review_has_no_blocking_finding_and_exact_P2_ledger():
    payload = _payload()
    assert payload["findings"]["P0"] == []
    assert payload["findings"]["P1"] == []
    assert tuple(row["finding_id"] for row in payload["findings"]["P2"]) == review.P2_IDS
    assert payload["verdict"]["P2_findings"] == 4


def test_FX_snapshot_lineage_and_source_semantics_recompute():
    payload = _payload()
    rows = review.validate_fx_snapshot(
        _private_raw("DEXUSEU_snapshot"),
        payload["verified_controls"]["FX_snapshot_lineage_sha256"],
    )
    assert len(rows) == 6911
    assert {row["source_ref"] for row in rows} == {"fred:DEXUSEU"}


def test_joint_chronology_and_returns_recompute_exactly():
    levels, returns = review.validate_joint_chronology(
        _private_raw("joint_EUR_levels"), _private_raw("joint_EUR_returns")
    )
    assert len(levels) == 183
    assert len(returns) == 182
    assert returns[0]["prior_anchor_date"] == levels[0]["anchor_date"]
    assert returns[-1]["current_anchor_date"] == levels[-1]["anchor_date"]


def test_forward_prior_ledger_is_strictly_pre_origin_and_hash_bound():
    _, returns = review.validate_joint_chronology(
        _private_raw("joint_EUR_levels"), _private_raw("joint_EUR_returns")
    )
    ledger = review.validate_forward_prior_ledger(
        _private_raw("forward_prior_input_ledger"), returns
    )
    assert len(ledger["entries"]) == 122
    assert ledger["entries"][0]["prior_row_count"] == 60
    assert ledger["entries"][-1]["prior_row_count"] == 181


def test_private_outputs_remain_private_and_public_values_remain_closed():
    payload = _payload()
    review._validate_private_permissions(review.REPO_ROOT, payload["private_files"])
    assert payload["verified_controls"]["public_artifacts_contain_no_observation_values"] is True
    assert payload["review_boundary"]["economic_results_interpreted"] is False


def test_no_inference_policy_or_capital_authority_is_opened():
    authority = _payload()["authority"]
    assert authority["later_code_controlled_lower_data_inference_successor_may_be_constructed"] is True
    assert all(authority[key] is False for key in review.FALSE_AUTHORITY_KEYS)


def test_review_artifact_mutation_fails_exact_identity(tmp_path):
    payload = _payload()
    payload["verdict"]["P1_findings"] = 1
    changed = tmp_path / "changed-review.json"
    changed.write_text(json.dumps(payload), encoding="ascii")
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="exact bytes"):
        review.load_validate_and_accept(path=changed)


def test_duplicate_or_nonfinite_review_JSON_fails_closed():
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="duplicate"):
        review._strict_json(b'{"a":1,"a":2}')
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="non-finite"):
        review._strict_json(b'{"a":NaN}')


def test_caller_cannot_substitute_a_reviewed_public_hash():
    payload = _payload()
    payload["reviewed_public_files"]["replay_verifier"]["sha256"] = "0" * 64
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="public identity"):
        review.validate_review_payload(payload, perform_replay=False)


def test_caller_cannot_substitute_a_private_hash():
    payload = _payload()
    payload["private_files"]["joint_EUR_returns"]["sha256"] = "0" * 64
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="private evidence ledger"):
        review.validate_review_payload(payload, perform_replay=False)


def test_FX_wrong_source_reference_or_duplicate_date_fails_closed():
    raw = _private_raw("DEXUSEU_snapshot")
    payload = _payload()
    lineage = payload["verified_controls"]["FX_snapshot_lineage_sha256"]
    wrong_source = _rewrite_csv(raw, lambda rows: rows[0].update(source_ref="other:DEXUSEU"))
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="source reference"):
        review.validate_fx_snapshot(wrong_source, lineage)
    duplicate = _rewrite_csv(raw, lambda rows: rows[1].update(date=rows[0]["date"]))
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="duplicate or nonascending"):
        review.validate_fx_snapshot(duplicate, lineage)


def test_anchor_staleness_or_return_mutation_fails_closed():
    levels_raw = _private_raw("joint_EUR_levels")
    returns_raw = _private_raw("joint_EUR_returns")
    stale = _rewrite_csv(levels_raw, lambda rows: rows[0].update(anchor_date="2011-05-20"))
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="seven-day"):
        review.validate_joint_chronology(stale, returns_raw)
    changed_return = _rewrite_csv(
        returns_raw, lambda rows: rows[0].update(global_public_equity="0")
    )
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="return recomputation"):
        review.validate_joint_chronology(levels_raw, changed_return)


def test_forward_prior_lookahead_or_digest_mutation_fails_closed():
    _, returns = review.validate_joint_chronology(
        _private_raw("joint_EUR_levels"), _private_raw("joint_EUR_returns")
    )
    payload = json.loads(_private_raw("forward_prior_input_ledger").decode("ascii"))
    payload["entries"][0]["prior_end_month"] = payload["entries"][0]["origin_month"]
    changed = json.dumps(payload, sort_keys=True).encode("ascii")
    with pytest.raises(review.CanonicalRealEvidenceV1ReviewError, match="chronology or digest"):
        review.validate_forward_prior_ledger(changed, returns)


def test_five_fold_equivalence_and_existing_runtime_remain_closed():
    payload = _payload()
    assert payload["successor_admission"]["accepted_use"] == "lower_data_research_inference_input_only"
    assert payload["successor_admission"]["five_fold_equivalence_authorized"] is False
    assert payload["authority"]["real_evidence_consumption_by_any_existing_inference_runtime_authorized"] is False
