#!/usr/bin/env python3
"""Publish the research-only D7 effective-breadth preview."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy.strategic_d7_breadth_v1 import build_breadth_preview


SOURCE = ROOT / "docs/fund/diversification-breadth-db1-result-v1-2026-08-24.json"
PUBLIC = ROOT / "docs/fund/strategic-d7-breadth-preview-v1-2026-08-24.json"
MEMO = ROOT / "docs/fund/strategic-d7-breadth-preview-v1-2026-08-24.md"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    source = json.loads(SOURCE.read_text(encoding="ascii"))
    payload = {
        "artifact": "strategic_d7_breadth_preview_v1",
        "as_of_date": "2026-08-24",
        **build_breadth_preview(source),
        "source_bindings": {"db1_result_sha256": digest(SOURCE)},
    }
    PUBLIC.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="ascii")

    base = payload["base"]
    rows = []
    for item in payload["candidate_extensions"]:
        rows.append(
            f"| {item['candidate_id']} | {item['ordinary_incremental_effective_rank']:+.2f} | "
            f"{item['downside_incremental_effective_rank']:+.2f} | {item['ordinary_observations']} | "
            f"{item['downside_observations']} | {item['counting_status']} |"
        )
    ordinary = base["ordinary"]
    downside = base["equity_downside_20pct"]
    rolling = base["rolling_36_month_effective_rank"]
    memo = f"""# D7 Effective-Breadth Research Preview V1

**As of:** 2026-08-24  
**Status:** research preview; not D7 metric admission

## Base

The five risky strategic sleeves measure **{ordinary['eigenvalue_effective_rank']:.2f}**
effective streams across {ordinary['observations']} monthly observations and
**{downside['eigenvalue_effective_rank']:.2f}** across {downside['observations']}
equity-downside observations. The rolling 36-month median is
**{rolling['median']:.2f}**, with a {rolling['minimum']:.2f}-{rolling['maximum']:.2f}
range.

| Candidate evidence | Ordinary increment | Downside increment | Ordinary N | Downside N | Status |
|---|---:|---:|---:|---:|---|
{chr(10).join(rows)}

## Boundary

These fields extend D7's research schema only. No candidate is admitted, no
after-cost product breadth is available, and no live policy exists. The AQR
series and direct trend remain mechanism/proxy evidence; QV remains prospective
and implementation-pending. No ranking, selection, allocation, deployment,
orders or trades follow.
"""
    MEMO.write_text(memo, encoding="ascii")
    print(json.dumps({"public": str(PUBLIC.relative_to(ROOT)), "sha256": digest(PUBLIC)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

