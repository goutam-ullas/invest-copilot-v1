"""V3 cash PDF supervisor accepting one exact parser correction warning."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
V2_SUPERVISOR = Path(__file__).with_name("run_cash_pdf_identity_supervisor_v2.py")
V2_SUPERVISOR_SHA256 = "d100159836562088318969e024101f01f0982808415f6ac96c7af4c355c93855"
V2_TERMINAL = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v2-terminal-state-2026-08-10.json"
V2_TERMINAL_SHA256 = "97c15880d9a6c45fc15f53a177f3785fc1d7802d98a8f1b955e562f3befefa3e"
V2_DIAGNOSTIC = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v2-failure-diagnostic-2026-08-10.json"
V2_DIAGNOSTIC_SHA256 = "fb6ae8e980b5881993a9176f677876551195a5200f7cf7474c17a61d99afaaaa"
EXPECTED_STDERR = b"Xref table not zero-indexed. ID numbers for objects will be corrected.\n"
EXPECTED_STDERR_SHA256 = "cd2b549b478b05bfb0f7e7d5f4f01538179a283b829239201a9020970a3f1fb1"
PRIVATE_ROOT = REPO_ROOT / "docs/fund/private/cash-pdf-identity-v3"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v3-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v3-terminal-state-2026-08-10.json"
RUN_ID = "SP2a_cash_PDF_identity_v3_2026_08_10_run_1"


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def load_v2_supervisor():
    path = V2_SUPERVISOR.resolve(strict=True)
    if sha256_bytes(path.read_bytes()) != V2_SUPERVISOR_SHA256:
        raise ValueError("v2 supervisor bytes differ")
    spec = importlib.util.spec_from_file_location("cash_pdf_identity_supervisor_v2_bound", path)
    if spec is None or spec.loader is None:
        raise ValueError("v2 supervisor import specification absent")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_predecessor() -> None:
    if sha256_bytes(V2_TERMINAL.read_bytes()) != V2_TERMINAL_SHA256:
        raise ValueError("v2 failed terminal differs")
    if sha256_bytes(V2_DIAGNOSTIC.read_bytes()) != V2_DIAGNOSTIC_SHA256:
        raise ValueError("v2 failure diagnostic differs")
    if sha256_bytes(EXPECTED_STDERR) != EXPECTED_STDERR_SHA256:
        raise ValueError("accepted parser warning differs")


def main() -> None:
    validate_predecessor()
    v2 = load_v2_supervisor()
    v2.validate_predecessor()
    base = v2.load_v1_supervisor()
    base.WORKER = v2.V2_WORKER
    base.WORKER_SHA256 = v2.V2_WORKER_SHA256
    base.PROFILE = v2.V2_PROFILE
    base.PROFILE_SHA256 = v2.V2_PROFILE_SHA256
    base.validate_inputs()
    staging = PRIVATE_ROOT.with_name(f".{PRIVATE_ROOT.name}.staging")
    if any(path.exists() for path in (PRIVATE_ROOT, staging, PUBLIC_RECEIPT, TERMINAL_STATE)):
        raise RuntimeError("cash PDF identity v3 one-shot output is occupied")
    base.write_exclusive(TERMINAL_STATE, base.canonical_bytes({"artifact":"cash_pdf_identity_v3_terminal","run_id":RUN_ID,"state":"RUNNING"}))
    base.fsync_directory(TERMINAL_STATE.parent)
    started = time.monotonic()
    try:
        command = ["/usr/bin/sandbox-exec", "-f", str(v2.V2_PROFILE), str(base.PYTHON), "-I", str(v2.V2_WORKER), str(base.INPUT)]
        environment = {"HOME":"/nonexistent","LANG":"C","PATH":"/usr/bin:/bin","PYTHONDONTWRITEBYTECODE":"1","PYTHONHASHSEED":"0"}
        returncode, stdout, stderr = v2.run_bounded_with_rss(command, environment)
        if returncode != 0 or stderr != EXPECTED_STDERR:
            raise RuntimeError("sandboxed v3 worker status or parser warning differs")
        worker_result = json.loads(stdout)
        base.validate_worker_result(worker_result)
        text = worker_result.pop("extracted_text")
        text_bytes = text.encode("utf-8")
        if sha256_bytes(text_bytes) != worker_result["extracted_text_sha256"]:
            raise ValueError("worker text hash differs")
        private_result = {
            "schema_version":"3.0",
            "artifact":"strategic_policy_cash_pdf_identity_v3_private_result",
            "run_id":RUN_ID,
            "worker_result":worker_result,
            "supervisor_evidence":{
                "v2_supervisor_sha256":V2_SUPERVISOR_SHA256,
                "v2_failed_terminal_sha256":V2_TERMINAL_SHA256,
                "v2_failure_diagnostic_sha256":V2_DIAGNOSTIC_SHA256,
                "accepted_parser_warning_sha256":sha256_bytes(stderr),
                "input_sha256":base.INPUT_SHA256,
                "process_group_peak_RSS_KiB":v2.OBSERVED_PEAK_RSS_KIB,
                "process_group_RSS_limit_KiB":v2.MAX_RSS_KIB,
                "RSS_poll_seconds":v2.POLL_SECONDS,
                "wall_seconds":round(time.monotonic()-started,6),
                "returncode":returncode
            }
        }
        staging.mkdir(parents=True, mode=0o700)
        result_bytes = base.canonical_bytes(private_result)
        base.write_exclusive(staging / "extracted-text.txt", text_bytes)
        base.write_exclusive(staging / "result.json", result_bytes)
        base.fsync_directory(staging)
        os.replace(staging, PRIVATE_ROOT)
        base.fsync_directory(PRIVATE_ROOT.parent)
        authority = {key:False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")}
        receipt = {"schema_version":"3.0","artifact":"strategic_policy_cash_pdf_identity_v3_public_receipt","run_id":RUN_ID,"status":"COMPLETED_IDENTITY_CANDIDATE" if worker_result["identity_candidate"] else "COMPLETED_IDENTITY_GAP","input_sha256":base.INPUT_SHA256,"pages_attempted":worker_result["pages_attempted"],"identity_candidate":worker_result["identity_candidate"],"provider_at_document_date_candidate":worker_result["provider_at_document_date_candidate"],"current_provider":"UNRESOLVED","accepted_parser_warning_sha256":sha256_bytes(stderr),"private_result_sha256":sha256_bytes(result_bytes),"extracted_text_sha256":sha256_bytes(text_bytes),"commit_status":"PENDING_TERMINAL_STATE","authority":authority}
        receipt_bytes = base.canonical_bytes(receipt)
        receipt_next = PUBLIC_RECEIPT.with_name(PUBLIC_RECEIPT.name + ".next")
        base.write_exclusive(receipt_next, receipt_bytes)
        terminal = {"schema_version":"3.0","artifact":"cash_pdf_identity_v3_terminal","run_id":RUN_ID,"state":"COMPLETED","private_result_sha256":sha256_bytes(result_bytes),"public_receipt_sha256":sha256_bytes(receipt_bytes),"authority":authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        base.write_exclusive(terminal_next, base.canonical_bytes(terminal))
        os.replace(receipt_next, PUBLIC_RECEIPT)
        base.fsync_directory(PUBLIC_RECEIPT.parent)
        os.replace(terminal_next, TERMINAL_STATE)
        base.fsync_directory(TERMINAL_STATE.parent)
    except BaseException as exc:
        authority = {key:False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")}
        failed = {"schema_version":"3.0","artifact":"cash_pdf_identity_v3_terminal","run_id":RUN_ID,"state":"FAILED_TERMINAL","failure_class":type(exc).__name__,"process_group_peak_RSS_KiB":v2.OBSERVED_PEAK_RSS_KIB,"private_root_published":PRIVATE_ROOT.is_dir(),"public_receipt_published":PUBLIC_RECEIPT.is_file(),"authority":authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        terminal_next.unlink(missing_ok=True)
        base.write_exclusive(terminal_next, base.canonical_bytes(failed))
        os.replace(terminal_next, TERMINAL_STATE)
        base.fsync_directory(TERMINAL_STATE.parent)
        raise


if __name__ == "__main__":
    main()
