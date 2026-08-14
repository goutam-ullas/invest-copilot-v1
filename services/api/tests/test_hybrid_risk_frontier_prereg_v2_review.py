from __future__ import annotations

import copy
import hashlib
import json

import pytest

from app.fund_policy import hybrid_risk_frontier_prereg_v2_review as review


ALWAYS_FALSE = tuple(review.AUTHORITY)


def _payload():
    return json.loads(review.DEFAULT_PATH.read_text(encoding="ascii"))


def _copy_review_closure(destination) -> None:
    preregistration = json.loads(
        (review.REPO_ROOT / review.REVIEWED_PACKAGE["preregistration"][0]).read_text(encoding="ascii")
    )
    paths = [
        review.DEFAULT_PATH.relative_to(review.REPO_ROOT),
        *(path for path, _ in review.REVIEWED_PACKAGE.values()),
        preregistration["bindings"]["owner_profile"]["path"],
        preregistration["bindings"]["superseded_v1_review"]["path"],
    ]
    for relative in paths:
        source = review.REPO_ROOT / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())


def test_exact_review_rejects_owner_consideration_and_preserves_all_authority_false():
    result = review.load_and_validate()
    assert result == {
        "valid": True,
        "verdict": "rejected_pending_remediation",
        "P0_findings": 0,
        "P1_findings": 6,
        "P2_findings": 2,
        **review.AUTHORITY,
    }
    assert all(result[key] is False for key in ALWAYS_FALSE)


def test_review_binds_exactly_the_three_requested_files():
    payload = _payload()
    assert set(payload["reviewed_package"]) == {"preregistration", "validator", "tests"}
    for key, (relative, expected_sha256) in review.REVIEWED_PACKAGE.items():
        path = review.REPO_ROOT / relative
        assert path.is_file() and not path.is_symlink()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256
        assert payload["reviewed_package"][key] == {"path": relative, "sha256": expected_sha256}


def test_findings_cover_requested_adversarial_surfaces_and_block_acceptance():
    payload = _payload()
    ids = [entry["finding_id"] for entries in payload["findings"].values() for entry in entries]
    joined = " ".join(ids).lower()
    for term in (
        "v1", "volatility_bands", "matched_risk", "optimizer", "pareto", "multiple_testing",
        "zero_weight", "validator_security",
    ):
        assert term in joined
    assert payload["verdict"]["P1_findings"] == len(payload["findings"]["P1"]) == 6
    assert payload["verdict"]["exact_package_accepted_for_owner_consideration"] is False
    assert payload["verdict"]["owner_acceptance_granted"] is False


def test_current_ceiling_tier_order_weights_and_paper_boundaries_are_independently_checked():
    prereg = json.loads((review.REPO_ROOT / review.REVIEWED_PACKAGE["preregistration"][0]).read_text(encoding="ascii"))
    frontier = prereg["strategic_risk_frontier"]
    assert tuple(frontier) == review.TIERS
    assert [frontier[tier]["weights"]["global_public_equity"] for tier in review.TIERS] == [0.25, 0.45, 0.65, 0.80, 1.00]
    assert all(sum(candidate["weights"].values()) == pytest.approx(1.0) for candidate in frontier.values())
    assert prereg["risk_preference_policy"]["current_owner_hard_volatility_ceiling"] == 0.10
    assert frontier["balanced"]["research_volatility_band"][1] == frontier["growth"]["research_volatility_band"][0] == 0.10
    for key in ("regime_bounded_tilt_common_volatility_control", "valuation_bounded_tilt_common_volatility_control", "managed_futures"):
        challenger = prereg["active_challengers"][key]
        assert challenger["capital_weight"] == 0.0
        assert challenger["status"].startswith("paper_only")


def test_bound_v1_review_demonstrates_the_unresolved_supersession_collision():
    prereg = json.loads((review.REPO_ROOT / review.REVIEWED_PACKAGE["preregistration"][0]).read_text(encoding="ascii"))
    binding = prereg["bindings"]["superseded_v1_review"]
    v1_review = json.loads((review.REPO_ROOT / binding["path"]).read_text(encoding="ascii"))
    assert hashlib.sha256((review.REPO_ROOT / binding["path"]).read_bytes()).hexdigest() == binding["sha256"]
    assert v1_review["verdict"]["exact_package_accepted_for_owner_consideration_only"] is True
    assert prereg["supersession"]["v1_owner_consideration_withdrawn"] is True


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(status="owner_accepted"),
        lambda p: p["verdict"].update(P1_findings=0),
        lambda p: p["verdict"].update(exact_package_accepted_for_owner_consideration=True),
        lambda p: p["verdict"].update(owner_acceptance_granted=True),
        lambda p: p["preserved_authority"].update(outcome_access_authorized=True),
        lambda p: p["preserved_authority"].update(optimizer_execution_authorized=True),
        lambda p: p["preserved_authority"].update(policy_weights_approved=True),
        lambda p: p["preserved_authority"].update(active_overlay_approved=True),
        lambda p: p["preserved_authority"].update(instrument_selection_authorized=True),
        lambda p: p["preserved_authority"].update(allocation_authorized=True),
        lambda p: p["preserved_authority"].update(capital_deployment_authorized=True),
        lambda p: p["preserved_authority"].update(orders_authorized=True),
        lambda p: p["preserved_authority"].update(trades_authorized=True),
    ],
)
def test_review_cannot_be_weakened_semantically(mutation):
    payload = copy.deepcopy(_payload())
    mutation(payload)
    with pytest.raises(review.HybridRiskFrontierV2ReviewError):
        review.validate_review_payload(payload)


def test_bound_package_hash_drift_fails_closed(tmp_path):
    _copy_review_closure(tmp_path)
    target = tmp_path / review.REVIEWED_PACKAGE["tests"][0]
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(review.HybridRiskFrontierV2ReviewError, match="reviewed tests bytes differ"):
        review.load_and_validate(repo_root=tmp_path)


def test_bound_package_symlink_fails_closed(tmp_path):
    _copy_review_closure(tmp_path)
    relative = review.REVIEWED_PACKAGE["validator"][0]
    target = tmp_path / relative
    target.unlink()
    target.symlink_to(review.REPO_ROOT / relative)
    with pytest.raises(OSError):
        review.load_and_validate(repo_root=tmp_path)


def test_review_artifacts_are_ascii_and_reviewed_files_remain_byte_identical():
    review.DEFAULT_PATH.read_bytes().decode("ascii")
    for relative, expected_sha256 in review.REVIEWED_PACKAGE.values():
        assert hashlib.sha256((review.REPO_ROOT / relative).read_bytes()).hexdigest() == expected_sha256
