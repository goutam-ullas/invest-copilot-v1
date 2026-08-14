"""Darwin-compatible resource-limit adapter for the reviewed v1 worker."""

from __future__ import annotations

import hashlib
import importlib.util
import resource
from pathlib import Path


V1_WORKER = Path(__file__).with_name("extract_cash_pdf_identity_worker_v1.py")
V1_WORKER_SHA256 = "c50b27704f358180bbea0bba1ab649b352d3f51592aa1fa652ab82198052aed2"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_v1_worker():
    path = V1_WORKER.resolve(strict=True)
    if sha256_file(path) != V1_WORKER_SHA256:
        raise ValueError("v1 worker bytes differ")
    spec = importlib.util.spec_from_file_location("cash_pdf_identity_worker_v1_bound", path)
    if spec is None or spec.loader is None:
        raise ValueError("v1 worker import specification absent")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def darwin_compatible_limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024, 256 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (16, 16))


def main() -> None:
    worker = load_v1_worker()
    worker.set_limits = darwin_compatible_limits
    worker.main()


if __name__ == "__main__":
    main()
