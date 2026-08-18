from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_factor_satellite_f3 import build_declaration, canonical_bytes, sha256_bytes  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    repo_root = pathlib.Path(__file__).resolve().parents[3]
    payload = build_declaration(repo_root)
    body = canonical_bytes(payload)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(body)
    print(json.dumps({"output": str(args.output), "sha256": sha256_bytes(body)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
