"""Run the cash PDF identity worker once in a network-denied sandbox."""

from __future__ import annotations

import hashlib
import json
import os
import selectors
import signal
import subprocess
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
PYTHON = REPO_ROOT / "services/api/private/runtimes/python-3.13.12-20260203/python/bin/python3.13"
PYTHON_SHA256 = "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"
WORKER = REPO_ROOT / "services/api/scripts/extract_cash_pdf_identity_worker_v1.py"
WORKER_SHA256 = "c50b27704f358180bbea0bba1ab649b352d3f51592aa1fa652ab82198052aed2"
PROFILE = REPO_ROOT / "services/api/config/fund_execution/cash_pdf_identity_worker_v1.sb"
PROFILE_SHA256 = "d9a8bea93dac8e0bc3ab87c5d845ae03899f1e87b2f6e2498b3ca99a2fc961bc"
INPUT = REPO_ROOT / "docs/fund/private/strategic-metadata-acquisition-v15/target-01-cash_EUR_overnight.raw"
INPUT_SHA256 = "c466e10763621f7271cd55d9873e398fb9e1464f883590420fe82352fb1740d5"
PRIVATE_ROOT = REPO_ROOT / "docs/fund/private/cash-pdf-identity-v1"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v1-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v1-terminal-state-2026-08-10.json"
RUN_ID = "SP2a_cash_PDF_identity_v1_2026_08_10_run_1"
WORKER_AUTHORITY_KEYS = {"current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades"}
WORKER_RESULT_KEYS = {"schema_version","artifact","input_sha256","input_bytes","pages_attempted","extracted_text","extracted_text_sha256","identity_candidate","provider_at_document_date_candidate","current_provider","match_offsets","runtime_executable_sha256","pypdf_tree_sha256","pypdf_package_tree_sha256","elapsed_seconds","CPU_user_seconds","CPU_system_seconds","peak_RSS","authority"}


def canonical_bytes(value) -> bytes:  # noqa: ANN001
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def write_exclusive(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())


def fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def validate_inputs() -> None:
    bindings = ((PYTHON, PYTHON_SHA256), (WORKER, WORKER_SHA256), (PROFILE, PROFILE_SHA256), (INPUT, INPUT_SHA256))
    for path, expected in bindings:
        if sha256_bytes(path.resolve(strict=True).read_bytes()) != expected:
            raise ValueError(f"bound input differs: {path.name}")
    if Path("/usr/bin/sandbox-exec").resolve(strict=True) != Path("/usr/bin/sandbox-exec"):
        raise ValueError("sandbox executable differs")


def run_bounded(command: list[str], environment: dict[str, str]) -> tuple[int, bytes, bytes]:
    process = subprocess.Popen(
        command,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    selector = selectors.DefaultSelector()
    streams = {process.stdout: ("stdout", 196608), process.stderr: ("stderr", 65536)}
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    for stream in streams:
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ)
    deadline = time.monotonic() + 10
    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("worker wall deadline exceeded")
            events = selector.select(min(remaining, 0.25))
            if not events and process.poll() is not None:
                events = [(key, selectors.EVENT_READ) for key in selector.get_map().values()]
            for key, _mask in events:
                chunk = os.read(key.fd, 8192)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                name, limit = streams[key.fileobj]
                buffers[name].extend(chunk)
                if len(buffers[name]) > limit:
                    raise ValueError(f"worker {name} limit exceeded")
        return process.wait(timeout=1), bytes(buffers["stdout"]), bytes(buffers["stderr"])
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=2)
        raise
    finally:
        selector.close()


def validate_worker_result(result: dict) -> None:
    if set(result) != WORKER_RESULT_KEYS:
        raise ValueError("worker result schema differs")
    if result["schema_version"] != "1.0" or result["artifact"] != "cash_pdf_identity_worker_v1_result":
        raise ValueError("worker result identity differs")
    if result["input_sha256"] != INPUT_SHA256 or result["input_bytes"] != 223267:
        raise ValueError("worker input evidence differs")
    if isinstance(result["pages_attempted"], bool) or not isinstance(result["pages_attempted"], int) or not 1 <= result["pages_attempted"] <= 3:
        raise ValueError("worker page bound differs")
    if result["runtime_executable_sha256"] != PYTHON_SHA256 or result["pypdf_tree_sha256"] != "9dfcf4758d3190e7ed7f59318afc5f1d41fddb7ad10c0d18449fc5b9b0df78fb" or result["pypdf_package_tree_sha256"] != "18cf0fee729a867c0fa7a8e81c6ae9659801a6ca101080ac4755809701fdb568":
        raise ValueError("worker runtime evidence differs")
    if not isinstance(result["identity_candidate"], bool) or result["provider_at_document_date_candidate"] is not result["identity_candidate"]:
        raise ValueError("worker candidate flags differ")
    if result["current_provider"] != "UNRESOLVED":
        raise ValueError("worker current-provider state differs")
    if set(result["authority"]) != WORKER_AUTHORITY_KEYS or any(value is not False for value in result["authority"].values()):
        raise ValueError("worker authority differs")
    if not isinstance(result["extracted_text"], str) or len(result["extracted_text"].encode("utf-8")) > 131072:
        raise ValueError("worker extracted text differs")
    if set(result["match_offsets"]) != {"ISIN", "provider"} or not all(isinstance(value, int) and not isinstance(value, bool) for value in result["match_offsets"].values()):
        raise ValueError("worker match offsets differ")
    numeric_metrics = (result["elapsed_seconds"], result["CPU_user_seconds"], result["CPU_system_seconds"])
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0 for value in numeric_metrics):
        raise ValueError("worker timing evidence differs")
    if isinstance(result["peak_RSS"], bool) or not isinstance(result["peak_RSS"], int) or result["peak_RSS"] < 0:
        raise ValueError("worker RSS evidence differs")


def main() -> None:
    validate_inputs()
    staging = PRIVATE_ROOT.with_name(f".{PRIVATE_ROOT.name}.staging")
    if any(path.exists() for path in (PRIVATE_ROOT, staging, PUBLIC_RECEIPT, TERMINAL_STATE)):
        raise RuntimeError("cash PDF identity one-shot output is occupied")
    write_exclusive(TERMINAL_STATE, canonical_bytes({"artifact":"cash_pdf_identity_v1_terminal","run_id":RUN_ID,"state":"RUNNING"}))
    fsync_directory(TERMINAL_STATE.parent)
    started = time.monotonic()
    try:
        command = ["/usr/bin/sandbox-exec", "-f", str(PROFILE), str(PYTHON), "-I", str(WORKER), str(INPUT)]
        environment = {"HOME":"/nonexistent","LANG":"C","PATH":"/usr/bin:/bin","PYTHONDONTWRITEBYTECODE":"1","PYTHONHASHSEED":"0"}
        returncode, stdout, stderr = run_bounded(command, environment)
        if returncode != 0 or stderr:
            raise RuntimeError("sandboxed worker failed")
        worker_result = json.loads(stdout)
        validate_worker_result(worker_result)
        text = worker_result.pop("extracted_text")
        if sha256_bytes(text.encode("utf-8")) != worker_result["extracted_text_sha256"]:
            raise ValueError("worker text hash differs")
        private_result = {
            "schema_version":"1.0",
            "artifact":"strategic_policy_cash_pdf_identity_v1_private_result",
            "run_id":RUN_ID,
            "worker_result":worker_result,
            "supervisor_evidence":{
                "worker_sha256":WORKER_SHA256,
                "sandbox_profile_sha256":PROFILE_SHA256,
                "input_sha256":INPUT_SHA256,
                "command_sha256":sha256_bytes(canonical_bytes(command)),
                "environment_sha256":sha256_bytes(canonical_bytes(environment)),
                "wall_seconds":round(time.monotonic()-started,6),
                "returncode":returncode
            }
        }
        staging.mkdir(parents=True, mode=0o700)
        text_bytes = text.encode("utf-8")
        result_bytes = canonical_bytes(private_result)
        write_exclusive(staging / "extracted-text.txt", text_bytes)
        write_exclusive(staging / "result.json", result_bytes)
        fsync_directory(staging)
        os.replace(staging, PRIVATE_ROOT)
        fsync_directory(PRIVATE_ROOT.parent)
        authority = {key:False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")}
        receipt = {
            "schema_version":"1.0",
            "artifact":"strategic_policy_cash_pdf_identity_v1_public_receipt",
            "run_id":RUN_ID,
            "status":"COMPLETED_IDENTITY_CANDIDATE" if worker_result["identity_candidate"] else "COMPLETED_IDENTITY_GAP",
            "input_sha256":INPUT_SHA256,
            "pages_attempted":worker_result["pages_attempted"],
            "identity_candidate":worker_result["identity_candidate"],
            "provider_at_document_date_candidate":worker_result["provider_at_document_date_candidate"],
            "current_provider":"UNRESOLVED",
            "private_result_sha256":sha256_bytes(result_bytes),
            "extracted_text_sha256":sha256_bytes(text_bytes),
            "commit_status":"PENDING_TERMINAL_STATE",
            "authority":authority
        }
        receipt_bytes = canonical_bytes(receipt)
        receipt_next = PUBLIC_RECEIPT.with_name(PUBLIC_RECEIPT.name + ".next")
        write_exclusive(receipt_next, receipt_bytes)
        terminal = {"schema_version":"1.0","artifact":"cash_pdf_identity_v1_terminal","run_id":RUN_ID,"state":"COMPLETED","private_result_sha256":sha256_bytes(result_bytes),"public_receipt_sha256":sha256_bytes(receipt_bytes),"authority":authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        write_exclusive(terminal_next, canonical_bytes(terminal))
        os.replace(receipt_next, PUBLIC_RECEIPT)
        fsync_directory(PUBLIC_RECEIPT.parent)
        os.replace(terminal_next, TERMINAL_STATE)
        fsync_directory(TERMINAL_STATE.parent)
    except BaseException as exc:
        failed_authority = {key:False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")}
        failed = {"schema_version":"1.0","artifact":"cash_pdf_identity_v1_terminal","run_id":RUN_ID,"state":"FAILED_TERMINAL","failure_class":type(exc).__name__,"private_root_published":PRIVATE_ROOT.is_dir(),"private_result_sha256":sha256_bytes((PRIVATE_ROOT / "result.json").read_bytes()) if (PRIVATE_ROOT / "result.json").is_file() else None,"public_receipt_published":PUBLIC_RECEIPT.is_file(),"public_receipt_sha256":sha256_bytes(PUBLIC_RECEIPT.read_bytes()) if PUBLIC_RECEIPT.is_file() else None,"authority":failed_authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        terminal_next.unlink(missing_ok=True)
        write_exclusive(terminal_next, canonical_bytes(failed))
        os.replace(terminal_next, TERMINAL_STATE)
        fsync_directory(TERMINAL_STATE.parent)
        raise


if __name__ == "__main__":
    main()
