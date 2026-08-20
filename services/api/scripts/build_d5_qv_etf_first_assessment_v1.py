"""Publish the bounded ETF-first QV implementation assessment."""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.fund_policy.d5_qv_etf_first import build_assessment, canonical_bytes  # noqa: E402


ROOT = pathlib.Path(__file__).resolve().parents[3]
OUTPUT = ROOT / "docs/fund/d5-qv-etf-first-assessment-v1-2026-08-18.json"


def main() -> int:
    payload = build_assessment(ROOT)
    OUTPUT.write_bytes(canonical_bytes(payload))
    print(json.dumps({
        "output": str(OUTPUT),
        "content_sha256": payload["content_sha256"],
        "cell_count": len(payload["cells"]),
        "authority": payload["authority"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
