"""Successor supervisor with a Darwin RSS watchdog for the cash PDF worker."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import selectors
import signal
import subprocess
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[3]
V1_SUPERVISOR = Path(__file__).with_name("run_cash_pdf_identity_supervisor_v1.py")
V1_SUPERVISOR_SHA256 = "cb4544d20dd710c67f7aaadf4c0f4495369e20553586f3b2102eabf3e8b3c0a9"
V2_WORKER = Path(__file__).with_name("extract_cash_pdf_identity_worker_v2.py")
V2_WORKER_SHA256 = "50993ecc93e80153778b054cf0ba57e2ae23f54b57fa50509c0eefa35b218819"
V2_PROFILE = REPO_ROOT / "services/api/config/fund_execution/cash_pdf_identity_worker_v2.sb"
V2_PROFILE_SHA256 = "3f319fe99717bbc13b56936793a155a456086a1d9e2739a9aa3b3c6de8a7b8d5"
PS = Path("/bin/ps")
PS_SHA256 = "88acdfd1d3c79ff9c997e335d335fd82377e1e4411ebd68f9ded217a89fe6beb"
V1_TERMINAL = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v1-terminal-state-2026-08-10.json"
V1_TERMINAL_SHA256 = "44d1dbb5965d2108f3e7c5624a613010d2c05fb295848662603d9d9d2f5e614d"
V1_DIAGNOSTIC = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v1-failure-diagnostic-2026-08-10.json"
V1_DIAGNOSTIC_SHA256 = "e43d62a37c65bfc65c29669493d389f1eb24446016807ab8f328d2038d66378f"
MAX_RSS_KIB = 256 * 1024
POLL_SECONDS = 0.05
WALL_SECONDS = 10
OBSERVED_PEAK_RSS_KIB = 0
PRIVATE_ROOT = REPO_ROOT / "docs/fund/private/cash-pdf-identity-v2"
PUBLIC_RECEIPT = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v2-public-receipt-2026-08-10.json"
TERMINAL_STATE = REPO_ROOT / "docs/fund/strategic-policy-cash-pdf-identity-v2-terminal-state-2026-08-10.json"
RUN_ID = "SP2a_cash_PDF_identity_v2_2026_08_10_run_1"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_v1_supervisor():
    path = V1_SUPERVISOR.resolve(strict=True)
    if sha256_file(path) != V1_SUPERVISOR_SHA256:
        raise ValueError("v1 supervisor bytes differ")
    spec = importlib.util.spec_from_file_location("cash_pdf_identity_supervisor_v1_bound", path)
    if spec is None or spec.loader is None:
        raise ValueError("v1 supervisor import specification absent")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_predecessor() -> None:
    bindings = (
        (V2_WORKER, V2_WORKER_SHA256),
        (V2_PROFILE, V2_PROFILE_SHA256),
        (PS, PS_SHA256),
        (V1_TERMINAL, V1_TERMINAL_SHA256),
        (V1_DIAGNOSTIC, V1_DIAGNOSTIC_SHA256),
    )
    for path, expected in bindings:
        if sha256_file(path.resolve(strict=True)) != expected:
            raise ValueError(f"v2 binding differs: {path.name}")


def read_process_group_rss_kib(process_group: int) -> int:
    observed = subprocess.run(
        [str(PS), "-o", "rss=", "-g", str(process_group)],
        capture_output=True,
        check=False,
        timeout=1,
        env={"PATH":"/usr/bin:/bin","LANG":"C"},
    )
    if observed.returncode != 0 or observed.stderr:
        raise RuntimeError("process-group RSS monitor failed")
    values = observed.stdout.split()
    if not values or not all(value.isdigit() for value in values):
        raise RuntimeError("process-group RSS monitor malformed")
    return sum(int(value) for value in values)


def run_bounded_with_rss(command: list[str], environment: dict[str, str]) -> tuple[int, bytes, bytes]:
    global OBSERVED_PEAK_RSS_KIB
    process = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    selector = selectors.DefaultSelector()
    streams = {process.stdout:("stdout",196608), process.stderr:("stderr",65536)}
    buffers = {"stdout":bytearray(), "stderr":bytearray()}
    for stream in streams:
        os.set_blocking(stream.fileno(), False)
        selector.register(stream, selectors.EVENT_READ)
    deadline = time.monotonic() + WALL_SECONDS
    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("worker wall deadline exceeded")
            if process.poll() is None:
                rss_kib = read_process_group_rss_kib(process.pid)
                OBSERVED_PEAK_RSS_KIB = max(OBSERVED_PEAK_RSS_KIB, rss_kib)
                if rss_kib > MAX_RSS_KIB:
                    raise MemoryError("worker RSS limit exceeded")
            events = selector.select(min(remaining, POLL_SECONDS))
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


def main() -> None:
    validate_predecessor()
    base = load_v1_supervisor()
    base.WORKER = V2_WORKER
    base.WORKER_SHA256 = V2_WORKER_SHA256
    base.PROFILE = V2_PROFILE
    base.PROFILE_SHA256 = V2_PROFILE_SHA256
    base.validate_inputs()
    staging = PRIVATE_ROOT.with_name(f".{PRIVATE_ROOT.name}.staging")
    if any(path.exists() for path in (PRIVATE_ROOT, staging, PUBLIC_RECEIPT, TERMINAL_STATE)):
        raise RuntimeError("cash PDF identity v2 one-shot output is occupied")
    base.write_exclusive(TERMINAL_STATE, base.canonical_bytes({"artifact":"cash_pdf_identity_v2_terminal","run_id":RUN_ID,"state":"RUNNING"}))
    base.fsync_directory(TERMINAL_STATE.parent)
    started = time.monotonic()
    try:
        command = ["/usr/bin/sandbox-exec", "-f", str(V2_PROFILE), str(base.PYTHON), "-I", str(V2_WORKER), str(base.INPUT)]
        environment = {"HOME":"/nonexistent","LANG":"C","PATH":"/usr/bin:/bin","PYTHONDONTWRITEBYTECODE":"1","PYTHONHASHSEED":"0"}
        returncode, stdout, stderr = run_bounded_with_rss(command, environment)
        if returncode != 0 or stderr:
            raise RuntimeError("sandboxed v2 worker failed")
        worker_result = json.loads(stdout)
        base.validate_worker_result(worker_result)
        text = worker_result.pop("extracted_text")
        text_bytes = text.encode("utf-8")
        if base.sha256_bytes(text_bytes) != worker_result["extracted_text_sha256"]:
            raise ValueError("worker text hash differs")
        private_result = {
            "schema_version":"2.0",
            "artifact":"strategic_policy_cash_pdf_identity_v2_private_result",
            "run_id":RUN_ID,
            "worker_result":worker_result,
            "supervisor_evidence":{
                "v1_supervisor_sha256":V1_SUPERVISOR_SHA256,
                "v2_worker_sha256":V2_WORKER_SHA256,
                "v2_sandbox_profile_sha256":V2_PROFILE_SHA256,
                "v1_failed_terminal_sha256":V1_TERMINAL_SHA256,
                "v1_failure_diagnostic_sha256":V1_DIAGNOSTIC_SHA256,
                "input_sha256":base.INPUT_SHA256,
                "process_group_peak_RSS_KiB":OBSERVED_PEAK_RSS_KIB,
                "process_group_RSS_limit_KiB":MAX_RSS_KIB,
                "RSS_poll_seconds":POLL_SECONDS,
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
        receipt = {
            "schema_version":"2.0",
            "artifact":"strategic_policy_cash_pdf_identity_v2_public_receipt",
            "run_id":RUN_ID,
            "status":"COMPLETED_IDENTITY_CANDIDATE" if worker_result["identity_candidate"] else "COMPLETED_IDENTITY_GAP",
            "input_sha256":base.INPUT_SHA256,
            "pages_attempted":worker_result["pages_attempted"],
            "identity_candidate":worker_result["identity_candidate"],
            "provider_at_document_date_candidate":worker_result["provider_at_document_date_candidate"],
            "current_provider":"UNRESOLVED",
            "private_result_sha256":base.sha256_bytes(result_bytes),
            "extracted_text_sha256":base.sha256_bytes(text_bytes),
            "commit_status":"PENDING_TERMINAL_STATE",
            "authority":authority
        }
        receipt_bytes = base.canonical_bytes(receipt)
        receipt_next = PUBLIC_RECEIPT.with_name(PUBLIC_RECEIPT.name + ".next")
        base.write_exclusive(receipt_next, receipt_bytes)
        terminal = {"schema_version":"2.0","artifact":"cash_pdf_identity_v2_terminal","run_id":RUN_ID,"state":"COMPLETED","private_result_sha256":base.sha256_bytes(result_bytes),"public_receipt_sha256":base.sha256_bytes(receipt_bytes),"authority":authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        base.write_exclusive(terminal_next, base.canonical_bytes(terminal))
        os.replace(receipt_next, PUBLIC_RECEIPT)
        base.fsync_directory(PUBLIC_RECEIPT.parent)
        os.replace(terminal_next, TERMINAL_STATE)
        base.fsync_directory(TERMINAL_STATE.parent)
    except BaseException as exc:
        authority = {key:False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")}
        failed = {"schema_version":"2.0","artifact":"cash_pdf_identity_v2_terminal","run_id":RUN_ID,"state":"FAILED_TERMINAL","failure_class":type(exc).__name__,"process_group_peak_RSS_KiB":OBSERVED_PEAK_RSS_KIB,"private_root_published":PRIVATE_ROOT.is_dir(),"public_receipt_published":PUBLIC_RECEIPT.is_file(),"authority":authority}
        terminal_next = TERMINAL_STATE.with_name(TERMINAL_STATE.name + ".next")
        terminal_next.unlink(missing_ok=True)
        base.write_exclusive(terminal_next, base.canonical_bytes(failed))
        os.replace(terminal_next, TERMINAL_STATE)
        base.fsync_directory(TERMINAL_STATE.parent)
        raise


if __name__ == "__main__":
    main()
