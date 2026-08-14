"""Isolated nonce-gated worker. Importing this module cannot access private data."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
import sys
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker

from app.fund_policy import lower_data_ten_candidate_kernel_v5_neutral as kernel
from app.fund_policy import private_evidence_parser_v5 as parser
from app.fund_policy.private_execution_permit_v5 import validate_signed_execution_permit


REPO_ROOT = Path(os.environ.get("FUND_PRIVATE_REPO_ROOT", Path(__file__).resolve().parents[4])).resolve()


class PrivateWorkerV3Error(ValueError):
    pass


def main() -> int:
    """Validate the signed nonce permit, then run or recover exactly one operation."""
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise PrivateWorkerV3Error(message)

    def canonical(payload: Mapping[str, Any]) -> bytes:
        return (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")

    try:
        nonce_fd = int(os.environ.pop("FUND_PRIVATE_EXECUTION_NONCE_FD"))
    except (KeyError, TypeError, ValueError) as exc:
        raise PrivateWorkerV3Error("inherited execution nonce descriptor is absent") from exc
    try:
        nonce = os.read(nonce_fd, 33)
        require(len(nonce) == 32 and os.read(nonce_fd, 1) == b"", "execution nonce descriptor differs")
    finally:
        os.close(nonce_fd)
    permit = validate_signed_execution_permit(nonce)
    try:
        runtime_fd = int(os.environ.pop("FUND_PRIVATE_RUNTIME_FD"))
    except (KeyError, TypeError, ValueError) as exc:
        raise PrivateWorkerV3Error("launcher runtime descriptor is absent") from exc
    try:
        runtime_metadata = os.fstat(runtime_fd)
        argv_metadata = os.stat(sys.argv[0])
        require(stat.S_ISREG(runtime_metadata.st_mode), "launcher runtime descriptor differs")
        require(sys.argv[0] == f"/dev/fd/{runtime_fd}", "worker was not started from the inherited runtime descriptor")
        require((runtime_metadata.st_ino, runtime_metadata.st_size) == (argv_metadata.st_ino, argv_metadata.st_size), "running archive is not the launcher runtime descriptor")
        os.lseek(runtime_fd, 0, os.SEEK_SET)
        runtime_digest = hashlib.sha256()
        while True:
            chunk = os.read(runtime_fd, 65_536)
            if not chunk:
                break
            runtime_digest.update(chunk)
        require(runtime_digest.hexdigest() == permit["executable_files"]["runtime_package"]["sha256"], "running archive hash differs")
    finally:
        os.close(runtime_fd)
    try:
        handoff_fd = int(os.environ.pop("FUND_PRIVATE_LAUNCH_HANDOFF_FD"))
    except (KeyError, TypeError, ValueError) as exc:
        raise PrivateWorkerV3Error("launcher handoff descriptor is absent") from exc
    try:
        handoff = os.read(handoff_fd, 33)
        require(len(handoff) == 32 and os.read(handoff_fd, 1) == b"", "launcher handoff differs")
    finally:
        os.close(handoff_fd)
    session_key = hashlib.sha256(b"stage4-private-executor-v5\x00" + nonce + handoff).digest()
    input_fd_raw = os.environ.pop("FUND_PRIVATE_INPUT_FD", "")
    input_fd = int(input_fd_raw) if input_fd_raw else -1

    def descend(root_fd: int, parts: tuple[str, ...], *, create_last: bool = False) -> int:
        current = os.dup(root_fd)
        try:
            for index, part in enumerate(parts):
                require(part not in {"", ".", ".."} and "/" not in part, "directory component differs")
                if create_last and index == len(parts) - 1:
                    try:
                        os.mkdir(part, 0o700, dir_fd=current)
                    except FileExistsError:
                        pass
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
                following = os.open(part, flags, dir_fd=current)
                metadata = os.fstat(following)
                require(stat.S_ISDIR(metadata.st_mode), "directory descriptor differs")
                os.close(current)
                current = following
            return current
        except Exception:
            os.close(current)
            raise

    def read_at(directory_fd: int, name: str) -> bytes | None:
        require("/" not in name and name not in {"", ".", ".."}, "file name differs")
        try:
            descriptor = os.open(name, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0), dir_fd=directory_fd)
        except FileNotFoundError:
            return None
        try:
            metadata = os.fstat(descriptor)
            require(stat.S_ISREG(metadata.st_mode) and metadata.st_size <= 20_000_000, "file descriptor differs")
            chunks = []
            remaining = metadata.st_size + 1
            while remaining:
                chunk = os.read(descriptor, min(65_536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            require(len(raw) == metadata.st_size, "file changed during read")
            return raw
        finally:
            os.close(descriptor)

    def create_at(directory_fd: int, name: str, raw: bytes) -> None:
        existing = read_at(directory_fd, name)
        if existing is not None:
            require(hmac.compare_digest(existing, raw), "existing transaction artifact differs")
            return
        temporary = f".{name}.{secrets.token_hex(16)}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=directory_fd)
        try:
            view = memoryview(raw)
            while view:
                written = os.write(descriptor, view)
                require(written > 0, "transaction write failed")
                view = view[written:]
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            try:
                os.link(temporary, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd, follow_symlinks=False)
            except FileExistsError:
                require(read_at(directory_fd, name) == raw, "concurrent transaction artifact differs")
            os.fsync(directory_fd)
        finally:
            os.unlink(temporary, dir_fd=directory_fd)

    repo_fd = os.open(REPO_ROOT, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    docs_fd = descend(repo_fd, ("docs", "fund"))
    schemas_fd = descend(docs_fd, ("schemas",))
    private_profile_fd = descend(repo_fd, ("services", "api", ".fund-account-truth", "pilot_project_owner_personal_fund"))
    result_fd = descend(private_profile_fd, ("stage4-ten-candidate-results-v5",), create_last=True)
    try:
        claim = {
            "artifact": "stage4_private_access_execution_claim_v5",
            "gate_SHA256": permit["gate_sha256"],
            "review_SHA256": permit["review_sha256"],
            "acceptance_SHA256": permit["acceptance_sha256"],
            "execution_nonce_SHA256": permit["execution_nonce_sha256"],
            "runtime_package_SHA256": permit["executable_files"]["runtime_package"]["sha256"],
            "launcher_handoff_SHA256": hashlib.sha256(handoff).hexdigest(),
        }
        claim["session_HMAC_SHA256"] = hmac.new(session_key, canonical(claim), hashlib.sha256).hexdigest()
        claim_raw = canonical(claim)
        existing_claim = read_at(docs_fd, "stage4-private-access-execution-claim-v5.json")
        recovery = existing_claim is not None
        if recovery:
            require(hmac.compare_digest(existing_claim, claim_raw), "execution claim differs")
        else:
            create_at(docs_fd, "stage4-private-access-execution-claim-v5.json", claim_raw)

        def validate_and_publish(bundle: Mapping[str, Any]) -> Mapping[str, Any]:
            require(set(bundle) == {"payload", "session_HMAC_SHA256"}, "bundle envelope differs")
            payload = bundle["payload"]
            require(isinstance(payload, dict) and set(payload) == {"result", "receipt", "permit"}, "bundle payload differs")
            expected_mac = hmac.new(session_key, canonical(payload), hashlib.sha256).hexdigest()
            require(hmac.compare_digest(str(bundle["session_HMAC_SHA256"]), expected_mac), "staged bundle authentication differs")
            expected_session = {key: permit[key] for key in ("gate_sha256", "review_sha256", "acceptance_sha256", "execution_nonce_sha256")}
            expected_session["launcher_handoff_SHA256"] = hashlib.sha256(handoff).hexdigest()
            require(payload["permit"] == expected_session, "staged permit differs")
            result = payload["result"]
            receipt = payload["receipt"]
            result_raw = canonical(result)
            receipt_raw = canonical(receipt)
            result_schema_raw = read_at(schemas_fd, "stage4-ten-candidate-private-result-v5.schema.json")
            receipt_schema_raw = read_at(schemas_fd, "stage4-ten-candidate-public-receipt-v5.schema.json")
            require(result_schema_raw is not None and receipt_schema_raw is not None, "frozen schemas are absent")
            require(hashlib.sha256(result_schema_raw).hexdigest() == permit["executable_files"]["private_result_schema"]["sha256"], "private schema differs")
            require(hashlib.sha256(receipt_schema_raw).hexdigest() == permit["executable_files"]["public_receipt_schema"]["sha256"], "receipt schema differs")
            result_errors = list(Draft202012Validator(json.loads(result_schema_raw), format_checker=FormatChecker()).iter_errors(json.loads(result_raw)))
            receipt_errors = list(Draft202012Validator(json.loads(receipt_schema_raw), format_checker=FormatChecker()).iter_errors(json.loads(receipt_raw)))
            require(not result_errors and not receipt_errors, "staged output schema differs")
            expected_candidates = [f"static_{name}" for name in kernel.ANCHORS] + [f"optimizer_{name}" for name in kernel.ANCHORS]
            require([item.get("candidate") for item in result.get("candidates", [])] == expected_candidates, "candidate identity or order differs")
            require(result.get("dataset_id") == f"exact_reviewed_private_evidence_{parser.PRIVATE_SHA256}" and result.get("source_kind") == "exact_reviewed_private_evidence", "result provenance differs")
            require(result.get("authority") == {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}, "result authority differs")
            require(result.get("winner") is None and result.get("ranking") is None and result.get("Pareto_owner_options") is None, "selection output opened")
            require(receipt.get("result_SHA256") == hashlib.sha256(result_raw).hexdigest(), "receipt result binding differs")
            create_at(result_fd, "result.json", result_raw)
            create_at(docs_fd, "stage4-ten-candidate-execution-receipt-v5-2026-08-08.json", receipt_raw)
            commit = {
                "artifact": "stage4_ten_candidate_execution_commit_v5",
                "claim_SHA256": hashlib.sha256(claim_raw).hexdigest(),
                "private_result_SHA256": hashlib.sha256(result_raw).hexdigest(),
                "public_receipt_SHA256": hashlib.sha256(receipt_raw).hexdigest(),
                "execution_nonce_SHA256": permit["execution_nonce_sha256"],
                "result_use_authorized": False,
                "trades_authorized": False,
            }
            commit["session_HMAC_SHA256"] = hmac.new(session_key, canonical(commit), hashlib.sha256).hexdigest()
            create_at(docs_fd, "stage4-ten-candidate-execution-commit-v5.json", canonical(commit))
            return receipt

        existing_bundle = read_at(result_fd, "staged-bundle.json")
        if recovery:
            require(existing_bundle is not None, "claimed execution has no authenticated recovery bundle")
            receipt = validate_and_publish(json.loads(existing_bundle.decode("ascii")))
            sys.stdout.buffer.write(canonical(receipt))
            return 0
        require(existing_bundle is None, "preexisting staged bundle rejected")

        try:
            require(input_fd >= 0, "launcher-opened private input descriptor is absent")
            metadata = os.fstat(input_fd)
            require(stat.S_ISREG(metadata.st_mode) and metadata.st_size == parser.PRIVATE_BYTES, "launcher-opened private input descriptor differs")
            chunks = []
            remaining = parser.PRIVATE_BYTES + 1
            while remaining:
                chunk = os.read(input_fd, min(65_536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
        finally:
            if input_fd >= 0:
                os.close(input_fd)
                input_fd = -1
        require(len(raw) == parser.PRIVATE_BYTES, "exact private input is absent")
        panel = parser.parse_exact_private_buffer(raw)
        fixture = {
            "dataset_kind": "synthetic_fixture",
            "dataset_id": "synthetic_lower_data_ten_candidate_v3_exact_transport",
            "month_ends": list(panel.month_ends),
            "sleeves": list(kernel.SLEEVES),
            "synthetic_returns": panel.returns.tolist(),
        }
        result = dict(kernel.execute_public_synthetic_equivalence(fixture))
        result["dataset_id"] = panel.dataset_id
        result["source_kind"] = "exact_reviewed_private_evidence"
        result["authority"] = {"private_execution_performed": True, "result_use_authorized": False, "selection_authorized": False, "Pareto_authorized": False, "trades_authorized": False}
        result_raw = canonical(result)
        files = permit["executable_files"]
        receipt = {
            "input_SHA256": parser.PRIVATE_SHA256,
            "reader_SHA256": files["exact_preimage_parser"]["sha256"],
            "kernel_SHA256": files["neutral_candidate_kernel"]["sha256"],
            "executor_SHA256": files["runtime_package"]["sha256"],
            "private_result_schema_SHA256": files["private_result_schema"]["sha256"],
            "public_receipt_schema_SHA256": files["public_receipt_schema"]["sha256"],
            "result_SHA256": hashlib.sha256(result_raw).hexdigest(),
            "authority": {"hash_only_receipt": True, "result_use_authorized": False, "selection_authorized": False, "trades_authorized": False},
        }
        session = {key: permit[key] for key in ("gate_sha256", "review_sha256", "acceptance_sha256", "execution_nonce_sha256")}
        session["launcher_handoff_SHA256"] = hashlib.sha256(handoff).hexdigest()
        payload = {"result": result, "receipt": receipt, "permit": session}
        bundle = {"payload": payload, "session_HMAC_SHA256": hmac.new(session_key, canonical(payload), hashlib.sha256).hexdigest()}
        # Validate every output branch before the durable staging boundary.
        result_schema_raw = read_at(schemas_fd, "stage4-ten-candidate-private-result-v5.schema.json")
        receipt_schema_raw = read_at(schemas_fd, "stage4-ten-candidate-public-receipt-v5.schema.json")
        require(result_schema_raw is not None and receipt_schema_raw is not None, "frozen schemas are absent")
        require(hashlib.sha256(result_schema_raw).hexdigest() == files["private_result_schema"]["sha256"], "private schema differs before staging")
        require(hashlib.sha256(receipt_schema_raw).hexdigest() == files["public_receipt_schema"]["sha256"], "receipt schema differs before staging")
        require(not list(Draft202012Validator(json.loads(result_schema_raw), format_checker=FormatChecker()).iter_errors(json.loads(result_raw))), "result schema differs before staging")
        require(not list(Draft202012Validator(json.loads(receipt_schema_raw), format_checker=FormatChecker()).iter_errors(receipt)), "receipt schema differs before staging")
        create_at(result_fd, "staged-bundle.json", canonical(bundle))
        receipt = validate_and_publish(bundle)
        sys.stdout.buffer.write(canonical(receipt))
        return 0
    finally:
        os.close(result_fd)
        os.close(private_profile_fd)
        os.close(schemas_fd)
        os.close(docs_fd)
        os.close(repo_fd)
        if input_fd >= 0:
            os.close(input_fd)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["main"]
