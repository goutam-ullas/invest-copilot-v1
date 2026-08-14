from __future__ import annotations

import calendar
import csv
import hashlib
import inspect
import io
import json
import os
import subprocess
import sys
import zipfile
import base64

import numpy as np
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.fund_policy import lower_data_ten_candidate_kernel_v2 as kernel_v2
from app.fund_policy import lower_data_ten_candidate_kernel_v5_neutral as kernel_v5
from app.fund_policy import private_evidence_parser_v5 as parser
from app.fund_policy import private_ten_candidate_launcher_v5 as launcher
from app.fund_policy import private_ten_candidate_worker_v5 as worker
from scripts import build_private_executor_v5_package as package_builder
from tests.test_private_execution_permit_v5 import _fixture


def _public_csv() -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(parser.HEADER)
    prior_anchor = "2011-05-31"
    year, month = 2011, 6
    for index in range(182):
        month_end = f"{year:04d}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
        current_anchor = "2026-07-24" if index == 181 else month_end
        writer.writerow((month_end, prior_anchor, current_anchor, *(["0"] * 6)))
        prior_anchor = current_anchor
        year, month = ((year + 1, 1) if month == 12 else (year, month + 1))
    return stream.getvalue().encode("ascii")


def _months() -> list[str]:
    raw = _public_csv().decode("ascii").splitlines()[1:]
    return [line.split(",", 1)[0] for line in raw]


def _kernel_fixture() -> dict:
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_v5_neutral_zero",
        "month_ends": _months(),
        "sleeves": list(kernel_v5.SLEEVES),
        "synthetic_returns": np.zeros((182, 6)).tolist(),
    }


def _all_eligible_fixture() -> dict:
    rng = np.random.default_rng(0)
    mean = np.array([0.06, 0.025, 0.03, 0.035, 0.03, 0.015]) / 12
    volatility = np.array([0.20, 0.07, 0.10, 0.16, 0.18, 0.01]) / np.sqrt(12)
    returns = mean + rng.standard_normal((182, 6)) * volatility
    return {
        "dataset_kind": "synthetic_fixture",
        "dataset_id": "synthetic_lower_data_ten_candidate_v3_v5_neutral_seed_0",
        "month_ends": _months(),
        "sleeves": list(kernel_v5.SLEEVES),
        "synthetic_returns": returns.tolist(),
    }


def test_parser_rejects_every_nonpreimage_and_contains_no_io_route(monkeypatch):
    raw = _public_csv()
    with pytest.raises(parser.PrivateEvidenceReaderError, match="identity differs"):
        parser.parse_exact_private_buffer(raw)
    monkeypatch.setattr(parser, "PRIVATE_SHA256", hashlib.sha256(raw).hexdigest())
    monkeypatch.setattr(parser, "PRIVATE_BYTES", len(raw))
    panel = parser.parse_exact_private_buffer(raw)
    assert panel.returns.shape == (182, 6) and panel.returns.flags.writeable is False
    assert parser.__all__ == ["ParsedPrivatePanel", "parse_exact_private_buffer"]
    assert not hasattr(parser, "PRIVATE_PATH") and not hasattr(parser, "read_exact_private_panel")


def test_neutral_v5_has_no_private_route_and_matches_v2_math():
    assert not hasattr(kernel_v5, "execute_authorized_private_matrix")
    assert all("private" not in name.lower() and "read" not in name.lower() for name in kernel_v5.__all__)
    assert kernel_v5.execute_public_synthetic_equivalence(_kernel_fixture()) == kernel_v2.execute_public_synthetic_equivalence(_kernel_fixture())


def test_neutral_v5_preserves_every_all_eligible_ledger_and_interval():
    fixture = _all_eligible_fixture()
    v2 = kernel_v2.execute_public_synthetic_equivalence(fixture)
    v5 = kernel_v5.execute_public_synthetic_equivalence(fixture)
    assert all(candidate["eligible"] for candidate in v5["candidates"])
    assert v5["candidates"] == v2["candidates"]
    assert v5["nominal_uncertainty"] == v2["nominal_uncertainty"]


def test_worker_import_has_no_private_open_or_publish_callable(monkeypatch):
    defined = {
        name for name, value in inspect.getmembers(worker, inspect.isfunction)
        if value.__module__ == worker.__name__
    }
    assert defined == {"main"}
    monkeypatch.delenv("FUND_PRIVATE_EXECUTION_NONCE_FD", raising=False)
    with pytest.raises(worker.PrivateWorkerV3Error, match="nonce descriptor is absent"):
        worker.main()


def test_launcher_rejects_before_subprocess_without_owner_nonce(monkeypatch):
    monkeypatch.delenv("FUND_PRIVATE_EXECUTION_NONCE_PATH", raising=False)
    with pytest.raises(launcher.PrivateLauncherV3Error, match="nonce path is absent"):
        launcher.execute_exact_private_once()


def test_runtime_package_build_is_byte_reproducible():
    first = package_builder.build()
    first_raw = package_builder.OUTPUT.read_bytes()
    second = package_builder.build()
    assert second == first and package_builder.OUTPUT.read_bytes() == first_raw
    with zipfile.ZipFile(package_builder.OUTPUT) as archive:
        assert archive.read("app/__init__.py") == b""
        assert archive.read("app/fund_policy/__init__.py") == b""
        for name, source in package_builder.SOURCES.items():
            assert archive.read(name) == source.read_bytes()


def test_v5_schema_accepts_every_failure_tag_and_rejects_mismatch():
    schema = json.loads((package_builder.API_ROOT.parents[1] / "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json").read_text())
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    names = [f"static_{name}" for name in kernel_v5.ANCHORS] + [f"optimizer_{name}" for name in kernel_v5.ANCHORS]
    cases = [
        ("static_per_rebalance_turnover_breach", {"origin": "2016-05-31", "measured_one_way_turnover": 0.3, "ceiling": 0.25, "trade_executed": False}),
        ("optimizer_origin_infeasible", {"origin": "2016-05-31", "candidates_generated": 3370, "feasible_candidates": 0, "relaxation_applied": False}),
        ("invalid_path_factor", {"origin": "2016-05-31", "trade_executed": True, "path_applied": False}),
        ("invalid_path_factor", {"origin": "2016-05-31", "target_units": [5, 6, 3, 2, 1, 3], "path_applied": False}),
        ("nonfinite_nominal_diagnostic", {"origin": "2026-07-31", "path_complete": True, "diagnostics_admitted": False}),
    ]
    candidates = []
    for index, name in enumerate(names):
        reason, event = cases[index % len(cases)]
        candidates.append({"candidate": name, "eligible": False, "failure_reason": reason, "failure_event": event, "canonical_ledger": [], "nominal_diagnostics": None})
    result = {
        "status": "attested_in_memory_matrix_diagnostics_only",
        "dataset_id": "exact_reviewed_private_evidence_" + "a" * 64,
        "source_kind": "exact_reviewed_private_evidence",
        "candidates": candidates,
        "nominal_uncertainty": {"status": "unavailable_incomplete_candidate_set", "partial_intervals_returned": False, "ineligible_candidates": names},
        "winner": None, "ranking": None, "Pareto_owner_options": None,
        "authority": {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False},
    }
    assert not list(validator.iter_errors(result))
    result["candidates"][0]["failure_event"] = cases[1][1]
    assert list(validator.iter_errors(result))
    result["candidates"][0]["failure_event"] = cases[0][1]
    result["candidates"][0]["failure_event"]["origin"] = "not-a-date"
    assert list(validator.iter_errors(result))


def test_actual_descriptor_package_executes_fresh_then_recovers_in_fake_repo(monkeypatch, tmp_path):
    nonce = b"r" * 32
    root = package_builder.API_ROOT.parents[1]
    owner_key = Ed25519PrivateKey.generate()
    reviewer_key = Ed25519PrivateKey.generate()
    test_trust = {
        "owner_profile_id": "pilot_project_owner_personal_fund",
        "owner": {"identity": "contact@example.com", "key_id": "owner-key", "ed25519_public_key_b64": base64.b64encode(owner_key.public_key().public_bytes_raw()).decode("ascii")},
        "reviewer": {"identity": "reviewer", "key_id": "reviewer-key", "ed25519_public_key_b64": base64.b64encode(reviewer_key.public_key().public_bytes_raw()).decode("ascii")},
    }
    test_trust_raw = (json.dumps(test_trust, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
    test_trust_hash = hashlib.sha256(test_trust_raw).hexdigest()
    permit_source = (root / "services/api/app/fund_policy/private_execution_permit_v5.py").read_bytes().replace(
        b"03a4473353e43d0d632602508a39d2f23aeb4d35a305852bf880f16077aade67",
        test_trust_hash.encode("ascii"),
    )
    fake_input = _public_csv()
    parser_source = (root / "services/api/app/fund_policy/private_evidence_parser_v5.py").read_bytes()
    parser_source = parser_source.replace(parser.PRIVATE_SHA256.encode("ascii"), hashlib.sha256(fake_input).hexdigest().encode("ascii"))
    parser_source = parser_source.replace(b"PRIVATE_BYTES = 63_884", f"PRIVATE_BYTES = {len(fake_input)}".encode("ascii"))
    test_package = tmp_path / "built-test-runtime.pyz"
    package_builder.build(output=test_package, source_overrides={
        "app/fund_policy/private_execution_permit_v5.py": permit_source,
        "app/fund_policy/private_evidence_parser_v5.py": parser_source,
    })
    overrides = {
        "permit_validator": permit_source,
        "launcher": (root / "services/api/app/fund_policy/private_ten_candidate_launcher_v5.py").read_bytes(),
        "isolated_worker": (root / "services/api/app/fund_policy/private_ten_candidate_worker_v5.py").read_bytes(),
        "exact_preimage_parser": parser_source,
        "neutral_candidate_kernel": (root / "services/api/app/fund_policy/lower_data_ten_candidate_kernel_v5_neutral.py").read_bytes(),
        "private_result_schema": (root / "docs/fund/schemas/stage4-ten-candidate-private-result-v5.schema.json").read_bytes(),
        "public_receipt_schema": (root / "docs/fund/schemas/stage4-ten-candidate-public-receipt-v5.schema.json").read_bytes(),
        "dependency_specification": (root / "services/api/requirements.txt").read_bytes(),
        "runtime_package": test_package.read_bytes(),
    }
    files = _fixture(monkeypatch, tmp_path, nonce=nonce, executable_overrides=overrides, owner_key=owner_key, reviewer_key=reviewer_key)
    docs = tmp_path / "docs/fund"
    for relative in (
        "docs/fund/stage4-private-evidence-adapter-contract-v2-independent-review-2026-08-08.json",
        "docs/fund/stage4-private-reader-kernel-construction-v1-independent-review-2026-08-08.json",
        "services/api/app/fund_policy/lower_data_ten_candidate_runtime_v3.py",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((root / relative).read_bytes())
    input_path = tmp_path / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-canonical-evidence-v1/joint-monthly-EUR-returns.csv"
    input_path.parent.mkdir(parents=True)
    input_path.write_bytes(fake_input)
    package_path = tmp_path / files["runtime_package"]["path"]
    result_dir = tmp_path / "services/api/.fund-account-truth/pilot_project_owner_personal_fund/stage4-ten-candidate-results-v5"

    def run_package_directly():
        read_fd, write_fd = os.pipe()
        os.write(write_fd, nonce)
        os.close(write_fd)
        package_fd = os.open(package_path, os.O_RDONLY)
        env = {"FUND_PRIVATE_EXECUTION_NONCE_FD": str(read_fd), "FUND_PRIVATE_RUNTIME_FD": str(package_fd), "FUND_PRIVATE_REPO_ROOT": str(tmp_path), "PATH": os.environ.get("PATH", "")}
        try:
            return subprocess.run([sys.executable, "-I", f"/dev/fd/{package_fd}"], env=env, pass_fds=(read_fd, package_fd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        finally:
            os.close(read_fd)
            os.close(package_fd)

    def run_package_by_path():
        read_fd, write_fd = os.pipe()
        os.write(write_fd, nonce)
        os.close(write_fd)
        package_fd = os.open(package_path, os.O_RDONLY)
        env = {"FUND_PRIVATE_EXECUTION_NONCE_FD": str(read_fd), "FUND_PRIVATE_RUNTIME_FD": str(package_fd), "FUND_PRIVATE_REPO_ROOT": str(tmp_path), "PATH": os.environ.get("PATH", "")}
        try:
            return subprocess.run([sys.executable, "-I", str(package_path)], env=env, pass_fds=(read_fd, package_fd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        finally:
            os.close(read_fd)
            os.close(package_fd)

    nonce_path = tmp_path / "owner-execution-nonce.bin"
    nonce_path.write_bytes(nonce)
    nonce_path.chmod(0o600)
    handoff_path = result_dir / "launcher-handoff.bin"
    monkeypatch.setenv("FUND_PRIVATE_EXECUTION_NONCE_PATH", str(nonce_path))
    monkeypatch.setattr(launcher, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(launcher, "RUNTIME_PACKAGE_PATH", package_path)
    monkeypatch.setattr(launcher, "PRIVATE_INPUT_PATH", input_path)
    monkeypatch.setattr(launcher, "HANDOFF_PATH", handoff_path)
    monkeypatch.setattr(launcher, "CLAIM_PATH", docs / "stage4-private-access-execution-claim-v5.json")
    monkeypatch.setattr(launcher, "EXPECTED_INPUT_SHA256", hashlib.sha256(fake_input).hexdigest())
    monkeypatch.setattr(launcher, "EXPECTED_INPUT_BYTES", len(fake_input))

    assert run_package_by_path().returncode != 0
    assert run_package_directly().returncode != 0
    receipt = launcher.execute_exact_private_once()
    assert receipt["input_SHA256"] == hashlib.sha256(fake_input).hexdigest()
    result = json.loads((result_dir / "result.json").read_bytes())
    assert len(result["candidates"]) == 10 and result["winner"] is None
    commit = json.loads((docs / "stage4-ten-candidate-execution-commit-v5.json").read_bytes())
    assert commit["result_use_authorized"] is False and commit["trades_authorized"] is False
    claim = json.loads((docs / "stage4-private-access-execution-claim-v5.json").read_bytes())
    assert len(claim["session_HMAC_SHA256"]) == 64
    assert len(claim["launcher_handoff_SHA256"]) == 64
    input_path.unlink()
    assert launcher.execute_exact_private_once() == receipt
    poisoned = json.loads((result_dir / "staged-bundle.json").read_bytes())
    poisoned["session_HMAC_SHA256"] = "0" * 64
    (result_dir / "staged-bundle.json").write_bytes((json.dumps(poisoned, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii"))
    with pytest.raises(launcher.PrivateLauncherV3Error, match="failed closed"):
        launcher.execute_exact_private_once()
