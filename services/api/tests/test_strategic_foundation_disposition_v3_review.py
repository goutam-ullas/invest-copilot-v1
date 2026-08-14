from __future__ import annotations

import pytest

from app.fund_policy import strategic_foundation_disposition_v3_review as review


def test_exact_reviewed_package_authorizes_development_only():
    assert review.validate_reviewed_package() == review.VERDICT
    assert review.VERDICT["exact_package_accepted"] is True
    assert review.VERDICT["baseline_preregistration_development_authorized"] is True
    for key, value in review.VERDICT.items():
        if key.endswith("_authorized") and key != "baseline_preregistration_development_authorized":
            assert value is False


def test_gate_rejects_changed_disposition_bytes(tmp_path):
    for relative, _ in review.REVIEWED_PACKAGE.values():
        source = review.REPO_ROOT / relative
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    disposition = tmp_path / review.REVIEWED_PACKAGE["disposition"][0]
    disposition.write_bytes(disposition.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="reviewed disposition bytes differ"):
        review.validate_reviewed_package(repo_root=tmp_path)


@pytest.mark.parametrize("package_key", ["validator", "tests"])
def test_gate_rejects_changed_implementation_or_tests(tmp_path, package_key):
    for relative, _ in review.REVIEWED_PACKAGE.values():
        source = review.REPO_ROOT / relative
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    target = tmp_path / review.REVIEWED_PACKAGE[package_key][0]
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(ValueError, match=f"reviewed {package_key} bytes differ"):
        review.validate_reviewed_package(repo_root=tmp_path)
