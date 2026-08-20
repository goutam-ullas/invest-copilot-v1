#!/usr/bin/env python3
"""Publish the outcome-blind D5 factor satellite dose inventory."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

from app.fund_policy.d5_factor_satellite_dose import (
    build_outcome_blind_inventory,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = REPO_ROOT / "services/api/config/fund_research/d5_factor_satellite_dose_v1.json"
DEFAULT_OUTPUT = REPO_ROOT / "docs/fund/d5-factor-satellite-dose-f0-inventory-v1-2026-08-16.json"


def atomic_write_json(path: Path, payload: dict) -> None:
    """Publish canonical output without exposing a partial destination file."""

    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("ascii")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if set(config) != {"schema_version", "program_id"}:
        raise ValueError("configuration fields differ")
    if config["schema_version"] != "1.0" or config["program_id"] != "d5_factor_satellite_dose:v1":
        raise ValueError("configuration identity differs")
    result = build_outcome_blind_inventory(repo_root=REPO_ROOT)
    atomic_write_json(args.output, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
