from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import run_fx_research_reconciliation_v27 as runner


def test_env_parser_accepts_database_or_neon_without_exposing_other_values(tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text(
        "IGNORED=secret\nNEON_CONN_STR = 'postgresql://example.neon.tech/db?sslmode=require'\n",
        encoding="utf-8",
    )
    monkeypatch_host = runner.EXPECTED_DATABASE_HOST_SHA256
    runner.EXPECTED_DATABASE_HOST_SHA256 = runner.sha256_bytes(b"example.neon.tech")
    try:
        hardened = runner.read_database_url(env)
        assert "sslmode=verify-full" in hardened
        assert "sslrootcert=system" in hardened
    finally:
        runner.EXPECTED_DATABASE_HOST_SHA256 = monkeypatch_host


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://example.neon.tech/db",
        "postgresql://example.com/db?sslmode=require",
        "sqlite:///tmp/db",
        "postgresql://example.neon.tech/db?sslmode=require&host=attacker.neon.tech",
    ],
)
def test_env_parser_rejects_wrong_provider_or_tls(tmp_path: Path, url: str):
    env = tmp_path / ".env"
    env.write_text(f"DATABASE_URL={url}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="endpoint or TLS"):
        runner.read_database_url(env)


def test_endpoint_dates_are_derived_from_hash_bound_anchor_manifest():
    assert runner.endpoint_dates() == ("2026-06-30", "2026-07-24")


def test_failed_v26_predecessor_is_exactly_bound():
    runner.verify_failed_v26_predecessor()


def test_public_receipt_redacts_values_and_retains_research_only_authority():
    private = {
        "endpoint_dates": ["2026-06-30", "2026-07-24"],
        "snapshot_identity_sha256": "1" * 64,
        "bound_sources_sha256": "2" * 64,
        "database_identity_sha256": "3" * 64,
        "outcomes": {
            "2026-06-30": {"value": "1.17", "proof": {"complete_candidate_count": 2}},
            "2026-07-24": {"value": "1.18", "proof": {"complete_candidate_count": 3}},
        },
    }
    body = runner.canonical_bytes(private)
    receipt = runner.build_public_receipt(private_bytes=body, private_result=private, runtime={})
    rendered = json.dumps(receipt)
    assert "1.17" not in rendered and "1.18" not in rendered
    assert "candidate_counts" not in rendered
    assert "endpoint_dates" not in rendered
    assert receipt["authority"]["allocation"] is False
    assert receipt["authority"]["deployment"] is False
    assert receipt["authority"]["orders"] is False
    assert receipt["authority"]["trades"] is False
    assert receipt["commit_status"] == "PENDING_TERMINAL_STATE"


def test_runtime_identity_rejects_substitution(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(runner.platform, "python_version", lambda: "3.13.11")
    with pytest.raises(ValueError, match="runtime identity differs"):
        runner.runtime_evidence()


def test_runtime_identity_rejects_package_tree_substitution(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(runner, "EXPECTED_EXECUTABLE_PATH", str(Path(runner.sys.executable).resolve()))
    monkeypatch.setattr(
        runner,
        "EXPECTED_EXECUTABLE_SHA256",
        runner.sha256_bytes(Path(runner.sys.executable).resolve().read_bytes()),
    )
    monkeypatch.setattr(
        runner,
        "EXPECTED_RUNTIME",
        {
            "implementation": runner.sys.implementation.name,
            "version": runner.platform.python_version(),
            "system": runner.platform.system(),
            "machine": runner.platform.machine(),
        },
    )
    monkeypatch.setattr(runner, "EXPECTED_PACKAGES", {"packaging": runner.importlib.metadata.version("packaging")})
    monkeypatch.setattr(runner, "EXPECTED_PACKAGE_TREE_HASHES", {"packaging": "0" * 64})
    with pytest.raises(ValueError, match="package tree binding differs"):
        runner.runtime_evidence()


def test_publish_staged_uses_no_replace_and_cleans_staging(tmp_path: Path):
    final = tmp_path / "receipt.json"
    staging = runner.stage_file(final, b"one")
    runner.publish_staged(staging, final)
    assert final.read_bytes() == b"one"
    assert not staging.exists()
    second = runner.stage_file(final, b"two")
    with pytest.raises(FileExistsError):
        runner.publish_staged(second, final)
    second.unlink()


def test_publication_evidence_detects_final_file_after_post_link_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    final = tmp_path / "receipt.json"
    staging = runner.stage_file(final, b"evidence")
    monkeypatch.setattr(runner, "fsync_directory", lambda _path: (_ for _ in ()).throw(OSError("fsync")))
    with pytest.raises(OSError, match="fsync"):
        runner.publish_staged(staging, final)
    assert runner.published_file_evidence(final) == (
        True,
        runner.sha256_bytes(b"evidence"),
    )
