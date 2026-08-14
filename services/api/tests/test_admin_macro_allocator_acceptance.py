from __future__ import annotations

import os
import json
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import admin_macro_allocator_acceptance as admin


def test_private_key_requires_owner_mode_and_rejects_symlink(tmp_path):
    path = tmp_path / "owner.key"
    path.write_bytes(Ed25519PrivateKey.generate().private_bytes_raw())
    path.chmod(0o600)
    assert isinstance(admin._private_key(str(path)), Ed25519PrivateKey)

    path.chmod(0o644)
    with pytest.raises(ValueError, match="mode 0600"):
        admin._private_key(str(path))

    path.chmod(0o600)
    link = tmp_path / "owner-link.key"
    os.symlink(path, link)
    with pytest.raises(ValueError, match="non-symlink"):
        admin._private_key(str(link))


def test_pinned_trust_matches_pilot_owner_and_clean_package():
    trust = admin._trust()
    assert trust["owner_profile_id"] == admin.OWNER_PROFILE
    assert trust["owner"]["identity"] == admin.OWNER_IDENTITY
    assert trust["reviewed_preflight_sha256"] == admin.PREFLIGHT_SHA256
    assert trust["frozen_evidence_digest"] == admin.EVIDENCE_DIGEST


def test_installer_does_not_import_environment_writer():
    assert "set_key" not in admin.__dict__


def test_installer_rejects_payload_for_unpinned_owner_before_database_access(tmp_path, monkeypatch):
    payload = tmp_path / "payload.json"
    review = tmp_path / "review.json"
    owner = tmp_path / "owner.json"
    payload.write_text(json.dumps({"owner_profile_id": "substitute-owner"}))
    review.write_text("{}")
    owner.write_text("{}")
    monkeypatch.setattr(admin, "get_engine", lambda: pytest.fail("database must not be opened"))
    with pytest.raises(ValueError, match="pinned signing trust"):
        admin.install(SimpleNamespace(payload=str(payload), review=str(review), owner=str(owner)))
