#!/usr/bin/env python3
"""Publish the modern multiplicative cash-hurdle convention bridge."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d2_cash_hurdle_bridge as bridge  # noqa: E402
from app.fund_policy import v6_modern_seven_point as ledger_api  # noqa: E402


PRIVATE = ROOT / "services/api/.fund-account-truth/pilot_project_owner_personal_fund"
LEDGER = PRIVATE / "v6-modern-seven-point-v2/ledger.jsonl"
EONIA = PRIVATE / "cash-benchmark/ecb-eonia-raw.csv"
ESTR = PRIVATE / "cash-benchmark/ecb-estr-raw.csv"
INPUT_HASHES = {
    "ledger": "42d9266cab46fa151177dfe6559afc6002feb81df0a0470ab172ec2ce2f848e5",
    "eonia": "7db144f104dcae42a072d79adb69407637bdd5c91a4afd1b77d27e36ede22458",
    "estr": "c60b74e9013aa2d409d75360cfb2668b4a5d8508e42763b61999f074d7fcafde",
}
OUTPUT = ROOT / "docs/fund/d2-modern-cash-hurdle-convention-bridge-2026-08-15.json"
MEMO = ROOT / "docs/fund/d2-modern-cash-hurdle-convention-bridge-2026-08-15.md"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _bound(path: Path, expected: str) -> bytes:
    raw = path.read_bytes()
    if _sha(raw) != expected:
        raise ValueError(f"input binding differs: {path.name}")
    return raw


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def main() -> None:
    result = bridge.build(
        ledger_api.parse_ledger_bytes(_bound(LEDGER, INPUT_HASHES["ledger"])),
        _bound(EONIA, INPUT_HASHES["eonia"]),
        _bound(ESTR, INPUT_HASHES["estr"]),
    )
    result["input_hashes"] = INPUT_HASHES
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    lines = [
        "# Modern Cash-Hurdle Convention Bridge",
        "",
        "**Status:** Research complete; no selection or portfolio authority.",
        "",
        "The multiplicative column applies the same economic hurdle form as D4/D4G: portfolio wealth must exceed policy-cash wealth multiplied by 1.025 per year. The modern policy-cash series and century bill proxies remain different sources and are not claimed equivalent.",
        "",
        "| Point | Additive 7y | Multiplicative 7y | Changed 7y | Additive 10y | Multiplicative 10y | Changed 10y |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for point in result["points"]:
        seven, ten = point["horizons"]["84"], point["horizons"]["120"]
        lines.append(
            f"| {point['point_id']} | {_pct(seven['additive_percentage_point']['clearance_rate'])} | "
            f"{_pct(seven['multiplicative_wealth']['clearance_rate'])} | {seven['classification_disagreement_count']}/45 | "
            f"{_pct(ten['additive_percentage_point']['clearance_rate'])} | "
            f"{_pct(ten['multiplicative_wealth']['clearance_rate'])} | {ten['classification_disagreement_count']}/9 |"
        )
    lines += [
        "",
        "The 45 seven-year and nine ten-year starts overlap and come from one distinct economic path per point. They are descriptive, not independent probability estimates.",
        "",
        f"- Result SHA-256: `{_sha(raw)}`",
        f"- Ledger SHA-256: `{INPUT_HASHES['ledger']}`",
        f"- EONIA SHA-256: `{INPUT_HASHES['eonia']}`",
        f"- ESTR SHA-256: `{INPUT_HASHES['estr']}`",
        "",
        "No selection, allocation, deployment, order, or trade authority is created.",
        "",
    ]
    memo = "\n".join(lines).encode("ascii")
    OUTPUT.write_bytes(raw)
    MEMO.write_bytes(memo)
    print(json.dumps({"json_sha256": _sha(raw), "memo_sha256": _sha(memo)}, sort_keys=True))


if __name__ == "__main__":
    main()
