"""Isolated, resource-limited worker for the acquired cash PDF."""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import io
import json
import os
import platform
import re
import resource
import sys
import time
from pathlib import Path


EXPECTED_RUNTIME = ("cpython", "3.13.12", "Darwin", "arm64")
EXPECTED_EXECUTABLE_SHA256 = "acb9914e9834d6b97c2883689da32bc33fa0820c48d704193001671f2abb52b6"
EXPECTED_LIBPYTHON_SHA256 = "f309093c918a873ef11428e7098ccd74d0f317f49217fa8e4741cfbc3d2fc85a"
EXPECTED_PYPDF_VERSION = "6.1.1"
EXPECTED_PYPDF_TREE_SHA256 = "9dfcf4758d3190e7ed7f59318afc5f1d41fddb7ad10c0d18449fc5b9b0df78fb"
EXPECTED_PYPDF_INIT_SHA256 = "612ff566b4378c13c7b1180cb2da89ac0b6cde5500a63fe530e30ae6a88b1b9c"
EXPECTED_PYPDF_PACKAGE_TREE_SHA256 = "18cf0fee729a867c0fa7a8e81c6ae9659801a6ca101080ac4755809701fdb568"
EXPECTED_INPUT_SHA256 = "c466e10763621f7271cd55d9873e398fb9e1464f883590420fe82352fb1740d5"
EXPECTED_INPUT_BYTES = 223267
MAX_PAGES = 3
MAX_TEXT_BYTES = 131072


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def canonical_bytes(value) -> bytes:  # noqa: ANN001
    return json.dumps(value, allow_nan=False, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def distribution_tree_hash(name: str) -> str:
    distribution = importlib.metadata.distribution(name)
    rows = []
    for relative in sorted(distribution.files or [], key=str):
        path = Path(distribution.locate_file(relative)).resolve(strict=True)
        if path.is_file():
            body = path.read_bytes()
            rows.append({"path": str(relative), "sha256": sha256_bytes(body), "size": len(body)})
    return sha256_bytes(canonical_bytes(rows))


def recursive_package_hash(root: Path) -> str:
    rows = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            body = path.read_bytes()
            rows.append({"path": str(path.relative_to(root)), "sha256": sha256_bytes(body), "size": len(body)})
    if not rows:
        raise ValueError("pypdf package inventory is empty")
    return sha256_bytes(canonical_bytes(rows))


def set_limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    for limit in (resource.RLIMIT_AS, resource.RLIMIT_DATA):
        resource.setrlimit(limit, (256 * 1024 * 1024, 256 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024, 256 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))


def verify_runtime() -> tuple[Path, Path]:
    identity = (sys.implementation.name, platform.python_version(), platform.system(), platform.machine())
    executable = Path(sys.executable).resolve(strict=True)
    libpython = executable.parents[1] / "lib" / "libpython3.13.dylib"
    if sys.flags.isolated != 1 or identity != EXPECTED_RUNTIME:
        raise ValueError("isolated runtime identity differs")
    if sha256_bytes(executable.read_bytes()) != EXPECTED_EXECUTABLE_SHA256:
        raise ValueError("runtime executable differs")
    if sha256_bytes(libpython.read_bytes()) != EXPECTED_LIBPYTHON_SHA256:
        raise ValueError("libpython differs")
    distribution = importlib.metadata.distribution("pypdf")
    if distribution.version != EXPECTED_PYPDF_VERSION or distribution_tree_hash("pypdf") != EXPECTED_PYPDF_TREE_SHA256:
        raise ValueError("pypdf distribution differs")
    return executable, Path(distribution.locate_file("")).resolve(strict=True)


def main() -> None:
    if len(sys.argv) != 2:
        raise ValueError("exactly one input is required")
    set_limits()
    started = time.monotonic()
    executable, site_root = verify_runtime()
    input_path = Path(sys.argv[1]).resolve(strict=True)
    body = input_path.read_bytes()
    if len(body) != EXPECTED_INPUT_BYTES or sha256_bytes(body) != EXPECTED_INPUT_SHA256:
        raise ValueError("input PDF differs")
    expected_origin = site_root / "pypdf" / "__init__.py"
    package_root = expected_origin.parent
    if recursive_package_hash(package_root) != EXPECTED_PYPDF_PACKAGE_TREE_SHA256:
        raise ValueError("pypdf pre-import package tree differs")
    specification = importlib.util.find_spec("pypdf")
    if specification is None or specification.origin is None:
        raise ValueError("pypdf import specification absent")
    specified_origin = Path(specification.origin).resolve(strict=True)
    if specified_origin != expected_origin or sha256_bytes(specified_origin.read_bytes()) != EXPECTED_PYPDF_INIT_SHA256:
        raise ValueError("pypdf pre-import origin differs")
    pypdf = importlib.import_module("pypdf")
    observed_origin = Path(pypdf.__file__).resolve(strict=True)
    if (
        observed_origin != expected_origin
        or sha256_bytes(observed_origin.read_bytes()) != EXPECTED_PYPDF_INIT_SHA256
        or distribution_tree_hash("pypdf") != EXPECTED_PYPDF_TREE_SHA256
        or recursive_package_hash(package_root) != EXPECTED_PYPDF_PACKAGE_TREE_SHA256
    ):
        raise ValueError("pypdf import origin differs")
    reader = pypdf.PdfReader(io.BytesIO(body), strict=True)
    if reader.is_encrypted:
        raise ValueError("encrypted PDF rejected")
    parts = []
    total = 0
    pages_attempted = 0
    for page_number, page in zip(range(1, MAX_PAGES + 1), reader.pages, strict=False):
        part = page.extract_text(extraction_mode="plain") or ""
        total += len(part.encode("utf-8"))
        if total > MAX_TEXT_BYTES:
            raise ValueError("extracted text limit exceeded")
        parts.append(part)
        pages_attempted = page_number
    text = re.sub(r"\s+", " ", "\n".join(parts)).strip()
    folded = text.casefold()
    isin_offset = folded.find("lu0290358497")
    provider_offset = folded.find("dws")
    identity = min(isin_offset, provider_offset) >= 0 and abs(isin_offset - provider_offset) <= 10000
    usage = resource.getrusage(resource.RUSAGE_SELF)
    result = {
        "schema_version": "1.0",
        "artifact": "cash_pdf_identity_worker_v1_result",
        "input_sha256": EXPECTED_INPUT_SHA256,
        "input_bytes": len(body),
        "pages_attempted": pages_attempted,
        "extracted_text": text,
        "extracted_text_sha256": sha256_bytes(text.encode("utf-8")),
        "identity_candidate": identity,
        "provider_at_document_date_candidate": identity,
        "current_provider": "UNRESOLVED",
        "match_offsets": {"ISIN": isin_offset, "provider": provider_offset},
        "runtime_executable_sha256": sha256_bytes(executable.read_bytes()),
        "pypdf_tree_sha256": EXPECTED_PYPDF_TREE_SHA256,
        "pypdf_package_tree_sha256": EXPECTED_PYPDF_PACKAGE_TREE_SHA256,
        "elapsed_seconds": round(time.monotonic() - started, 6),
        "CPU_user_seconds": round(usage.ru_utime, 6),
        "CPU_system_seconds": round(usage.ru_stime, 6),
        "peak_RSS": usage.ru_maxrss,
        "authority": {key: False for key in ("current_provider_promotion","benchmark_history","return_methodology","SP2b_admission","calibration","selection","allocation","deployment","orders","trades")},
    }
    payload = canonical_bytes(result)
    if len(payload) > 196608:
        raise ValueError("worker output limit exceeded")
    os.write(1, payload)


if __name__ == "__main__":
    main()
