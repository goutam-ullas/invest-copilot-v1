from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from app.fund_policy import strategic_foundation_disposition_v2 as reviewed
from app.fund_policy import strategic_foundation_disposition_v2_review as review


def test_repository_review_is_exact_and_fail_closed():
    result = review.load_and_validate()
    assert result == {
        "valid": True,
        "exact_package_accepted": False,
        "baseline_preregistration_development_authorized": False,
        "weights_authorized": False,
        "outcome_access_authorized": False,
        "allocation_authorized": False,
        "capital_deployment_authorized": False,
        "orders_authorized": False,
        "trades_authorized": False,
        "p1_findings": 4,
        "p2_findings": 1,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [("owner_profile_id", "attacker_owner"), ("as_of_date", "1900-01-01")],
)
def test_review_reproduces_detached_digest_identity_rebinding(field, value):
    payload = json.loads(reviewed.DEFAULT_PATH.read_text(encoding="ascii"))
    payload[field] = value
    result = reviewed.validate(payload, raw_sha256=reviewed.ARTIFACT_SHA256)
    assert result["baseline_development_authorized"] is True


def test_review_reproduces_hash_then_parse_authority_substitution(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    for relative, _digest, _verdict_key in reviewed.BINDINGS.values():
        source = reviewed.REPO_ROOT / relative
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    target_relative, target_digest, verdict_key = reviewed.BINDINGS["accepted_v10_review"]
    target = root / target_relative
    real_sha = reviewed._sha

    def hash_then_substitute(path: Path) -> str:
        digest = real_sha(path)
        if path == target:
            path.write_text(
                json.dumps(
                    {
                        "verdict": {
                            verdict_key: True,
                            "operational_or_capital_authority_granted": True,
                            "trades_authorized": True,
                        }
                    }
                ),
                encoding="ascii",
            )
        return digest

    monkeypatch.setattr(reviewed, "_sha", hash_then_substitute)
    payload = json.loads(reviewed.DEFAULT_PATH.read_text(encoding="ascii"))
    result = reviewed.validate(payload, repo_root=root, raw_sha256=reviewed.ARTIFACT_SHA256)
    assert result["baseline_development_authorized"] is True
    assert target_digest != hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "mutation",
    [
        lambda payload: payload["verdict"].update(baseline_preregistration_development_authorized=True),
        lambda payload: payload["verdict"].update(weights_authorized=True),
        lambda payload: payload["verdict"].update(outcome_access_authorized=True),
        lambda payload: payload["verdict"].update(allocation_authorized=True),
        lambda payload: payload["verdict"].update(capital_deployment_authorized=True),
        lambda payload: payload["verdict"].update(orders_authorized=True),
        lambda payload: payload["verdict"].update(trades_authorized=True),
        lambda payload: payload.update(weights={"equity": 1.0}),
        lambda payload: payload["findings"].pop("F01_detached_digest_allows_governance_identity_rebinding"),
        lambda payload: payload["reviewed_package"]["validator"].update(sha256="0" * 64),
    ],
)
def test_review_mutation_and_authority_escalation_fail_exact_bytes(mutation):
    payload = json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))
    mutation(payload)
    raw = json.dumps(payload, sort_keys=True).encode("ascii")
    with pytest.raises(ValueError):
        review.validate_review_bytes(raw)


def test_review_rejects_bound_package_byte_drift(tmp_path):
    root = tmp_path / "repo"
    for bindings in (review.REVIEWED_PACKAGE, review.UPSTREAM):
        for relative, _digest in bindings.values():
            source = review.REPO_ROOT / relative
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    disposition_path = root / review.REVIEWED_PACKAGE["disposition"][0]
    disposition_path.write_bytes(disposition_path.read_bytes() + b"\n")
    with pytest.raises(ValueError):
        review.validate_review_bytes(review.DEFAULT_PATH.read_bytes(), repo_root=root)


def test_review_rejects_symlinked_bound_artifact(tmp_path):
    root = tmp_path / "repo"
    for bindings in (review.REVIEWED_PACKAGE, review.UPSTREAM):
        for relative, _digest in bindings.values():
            source = review.REPO_ROOT / relative
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    validator_path = root / review.REVIEWED_PACKAGE["validator"][0]
    original = tmp_path / "validator.py"
    validator_path.replace(original)
    validator_path.symlink_to(original)
    with pytest.raises(ValueError):
        review.validate_review_bytes(review.DEFAULT_PATH.read_bytes(), repo_root=root)


def test_review_source_does_not_import_or_execute_reviewed_validator():
    source = Path(review.__file__).read_text(encoding="ascii")
    assert "import strategic_foundation_disposition_v2" not in source
    assert "from app.fund_policy import strategic_foundation_disposition_v2" not in source
