"""Launch the exact signed private runtime package through verified descriptors."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from app.fund_policy.private_execution_permit_v4 import REPO_ROOT, validate_signed_execution_permit


RUNTIME_PACKAGE_PATH = REPO_ROOT / "services/api/private-runtime/stage4-private-executor-v4.pyz"


class PrivateLauncherV3Error(ValueError):
    pass


def _owner_nonce_descriptor() -> tuple[int, bytes]:
    raw_path = os.environ.get("FUND_PRIVATE_EXECUTION_NONCE_PATH")
    if not raw_path:
        raise PrivateLauncherV3Error("owner execution nonce path is absent")
    path = Path(raw_path)
    if not path.is_absolute():
        raise PrivateLauncherV3Error("owner execution nonce path must be absolute")
    metadata = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600:
        raise PrivateLauncherV3Error("owner execution nonce must be an owner-controlled 0600 regular file")
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino, opened.st_size) != (metadata.st_dev, metadata.st_ino, 32):
            raise PrivateLauncherV3Error("owner execution nonce descriptor differs")
        nonce = os.read(descriptor, 33)
        if len(nonce) != 32 or os.read(descriptor, 1) != b"":
            raise PrivateLauncherV3Error("owner execution nonce must contain exactly 32 bytes")
        os.lseek(descriptor, 0, os.SEEK_SET)
        return descriptor, nonce
    except Exception:
        os.close(descriptor)
        raise


def execute_exact_private_once() -> dict[str, Any]:
    """Validate signed authority and execute the exact reviewed runtime package."""
    nonce_fd, nonce = _owner_nonce_descriptor()
    package_fd = -1
    try:
        permit = validate_signed_execution_permit(nonce)
        package_fd = os.open(RUNTIME_PACKAGE_PATH, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
        metadata = os.fstat(package_fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise PrivateLauncherV3Error("runtime package is not a regular file")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(package_fd, 65_536)
            if not chunk:
                break
            digest.update(chunk)
        if digest.hexdigest() != permit["executable_files"]["runtime_package"]["sha256"]:
            raise PrivateLauncherV3Error("opened runtime package differs from signed permit")
        os.lseek(package_fd, 0, os.SEEK_SET)
        environment = {
            "FUND_PRIVATE_EXECUTION_NONCE_FD": str(nonce_fd),
            "FUND_PRIVATE_RUNTIME_FD": str(package_fd),
            "FUND_PRIVATE_REPO_ROOT": str(REPO_ROOT),
            "PATH": os.environ.get("PATH", ""),
        }
        completed = subprocess.run(
            [sys.executable, "-I", f"/dev/fd/{package_fd}"],
            env=environment,
            pass_fds=(nonce_fd, package_fd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=900,
        )
        if completed.returncode != 0:
            raise PrivateLauncherV3Error(f"isolated private worker failed closed with status {completed.returncode}")
        try:
            receipt = json.loads(completed.stdout.decode("ascii"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PrivateLauncherV3Error("isolated worker receipt differs") from exc
        if receipt.get("authority") != {"hash_only_receipt": True, "result_use_authorized": False, "selection_authorized": False, "trades_authorized": False}:
            raise PrivateLauncherV3Error("isolated worker authority differs")
        return receipt
    finally:
        os.close(nonce_fd)
        if package_fd >= 0:
            os.close(package_fd)


__all__ = ["execute_exact_private_once"]
