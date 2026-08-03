from __future__ import annotations

import json

import pytest

from scripts.init_fund_account_evidence import (
    DEFAULT_PRIVATE_EVIDENCE_BASE,
    REPOSITORY_ROOT,
    initialize_bundle,
    seal_bundle,
)
from app.fund_policy.owner_config import DEFAULT_OWNER_PROFILE_PATH


def _write_scope_files(manifest_path):
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    scope = payload["account_scope_evidence"]
    (manifest_path.parent / scope["provider_path"]).write_text("provider", encoding="utf-8")
    (manifest_path.parent / scope["owner_confirmation_path"]).write_text("owner", encoding="utf-8")
    return payload


def test_initializer_requires_private_workspace_and_sets_permissions(tmp_path):
    assert DEFAULT_PRIVATE_EVIDENCE_BASE.name == ".fund-account-truth"
    with pytest.raises(ValueError, match=".fund-account-truth"):
        initialize_bundle(tmp_path / "public", DEFAULT_OWNER_PROFILE_PATH)

    root = tmp_path / ".fund-account-truth" / "pilot"
    manifest = initialize_bundle(root, DEFAULT_OWNER_PROFILE_PATH)

    assert manifest.stat().st_mode & 0o777 == 0o600
    assert root.stat().st_mode & 0o777 == 0o700
    assert root.parent.stat().st_mode & 0o777 == 0o700


def test_sealer_rejects_path_escape_and_duplicate_content(tmp_path):
    root = tmp_path / ".fund-account-truth" / "pilot"
    manifest_path = initialize_bundle(root, DEFAULT_OWNER_PROFILE_PATH)
    payload = _write_scope_files(manifest_path)
    payload["files"][0]["path"] = "../outside.csv"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="unsafe or duplicate evidence path"):
        seal_bundle(manifest_path)

    second_manifest = initialize_bundle(
        tmp_path / ".fund-account-truth" / "second", DEFAULT_OWNER_PROFILE_PATH
    )
    payload = _write_scope_files(second_manifest)
    for item in payload["files"]:
        (second_manifest.parent / item["path"]).write_text(item["section"], encoding="utf-8")
    duplicate_source = second_manifest.parent / payload["files"][0]["path"]
    duplicate_target = second_manifest.parent / payload["files"][1]["path"]
    duplicate_target.write_bytes(duplicate_source.read_bytes())

    with pytest.raises(ValueError, match="duplicate evidence content"):
        seal_bundle(second_manifest)


def test_initializer_rejects_symlinked_workspace_components(tmp_path):
    base = tmp_path / ".fund-account-truth"
    outside = tmp_path / "outside"
    base.mkdir()
    outside.mkdir()
    (base / "pilot").symlink_to(outside, target_is_directory=True)

    with pytest.raises(OSError):
        initialize_bundle(base / "pilot", DEFAULT_OWNER_PROFILE_PATH)
    assert not (outside / "manifest.json").exists()


def test_initializer_rejects_noncanonical_in_repository_root():
    root = REPOSITORY_ROOT / "private-exports" / ".fund-account-truth" / "pilot"

    with pytest.raises(ValueError, match="canonical gitignored"):
        initialize_bundle(root, DEFAULT_OWNER_PROFILE_PATH)
    assert not root.exists()
