#!/usr/bin/env python3
"""Publish the V9 convergence kit with reviewed base-D6 robustness."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import v9_frontier_decision_kit as v9  # noqa: E402
from scripts import build_v7_frontier_decision_kit as v7_publisher  # noqa: E402


DOCS = ROOT / "docs/fund"
V7 = DOCS / "v7-frontier-convergence-kit-v1-2026-08-15.json"
V7_SHA256 = "f18b7464d99cbdd6d8f899ad7f895111b24f0b2b3ab7e5e03735d61717484aad"
V7_REVIEW = DOCS / "v7-frontier-convergence-kit-v1-terminal-independent-review-2026-08-15.md"
V7_REVIEW_SHA256 = "67075a6dbeb57215c2b8efda151bafb2c23ff1bdb7e915337abcc9d9c6086171"
D6 = DOCS / "d6-base-scenario-robustness-result-v1-2026-08-15.json"
D6_SHA256 = "f3352efba3e380e785d4136e1fbf5956eb4de397bb80f72a3291f1fa266dea4c"
D6_REVIEW = DOCS / "d6-base-scenario-robustness-result-v1-terminal-independent-review-2026-08-15.md"
D6_REVIEW_SHA256 = "38b826e5170e401653133d72666661fe7c20cc89a18903cd1be740d3f7405b48"
V8 = DOCS / "v8-convention-tax-and-optional-sleeve-dependency-amendment-2026-08-15.md"
V8_SHA256 = "2817aedd083072321009c02570ee6bbb1f5840e4583158b583005e450c304ed9"
V8_REVIEW = DOCS / "v8-convention-tax-and-optional-sleeve-dependency-terminal-independent-review-2026-08-15.md"
V8_REVIEW_SHA256 = "0854d709ba485599d4d2fff43586a8346bf45a905a5fbd6a8da4178df13ebefb"
V7_PUBLISHER = ROOT / "services/api/scripts/build_v7_frontier_decision_kit.py"
V7_PUBLISHER_SHA256 = "22e9986b1e2aefd577d545a8fd7a5535ae7d60d2dcb8f032d7ad613564b817b8"
V6_PUBLISHER = ROOT / "services/api/scripts/build_v6_frontier_decision_kit.py"
V6_PUBLISHER_SHA256 = "f277c4c8c33d7cf886955904f730a9f8bc8db5897cfac8463536632e51b887ed"
OUTPUT_JSON = DOCS / "v9-frontier-convergence-kit-v1-2026-08-15.json"
OUTPUT_MEMO = DOCS / "v9-frontier-convergence-kit-v1-2026-08-15.md"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _publish_pair(result_raw: bytes, memo_raw: bytes) -> str:
    if OUTPUT_JSON.exists() or OUTPUT_MEMO.exists():
        if (
            OUTPUT_JSON.exists()
            and OUTPUT_MEMO.exists()
            and OUTPUT_JSON.read_bytes() == result_raw
            and OUTPUT_MEMO.read_bytes() == memo_raw
        ):
            return "ALREADY_IDENTICAL"
        raise FileExistsError("V9 publication path already exists or is partial")
    with OUTPUT_JSON.open("xb") as handle:
        handle.write(result_raw)
    try:
        with OUTPUT_MEMO.open("xb") as handle:
            handle.write(memo_raw)
    except BaseException:
        OUTPUT_JSON.unlink(missing_ok=True)
        OUTPUT_MEMO.unlink(missing_ok=True)
        raise
    return "PUBLISHED_NEW"


def _scenario_section(result: dict) -> str:
    lines = [
        "## Base Scenario Robustness",
        "",
        "Each cell applies the frozen frontier weights to one complete 12-month joint sleeve-return vector. Lower, point, and upper are sensitivity cases, not probabilities, confidence intervals, or forecasts. Narratives may overlap and are never averaged or ranked.",
        "",
        "| Scenario | R04 L/P/U | R06 L/P/U | R08 L/P/U | R10 L/P/U | R12 L/P/U | R14 L/P/U | R16 L/P/U |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scenario_id in v9.SCENARIO_IDS:
        cells = []
        label = None
        for point in result["points"]:
            scenario = next(row for row in point["scenario_robustness"] if row["scenario_id"] == scenario_id)
            label = scenario["label"]
            by_case = {case["case_id"]: case for case in scenario["cases"]}
            cells.append(" / ".join(_pct(by_case[case]["portfolio_return"]) for case in v9.CASE_IDS))
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "The JSON retains all 1,008 sleeve contributions. Prolonged real stagnation is a first-year nominal effect only; the D4 and D4G panels remain the evidence for multi-year real-wealth endurance.",
        "",
        "## Convergence Status",
        "",
        "Base D6 robustness and the V8 convention/tax disposition are complete. D5 successors remain unavailable and zero-weight but do not block the unaugmented frontier. The remaining hard research path is D3 exact-instrument and transition evidence, completion of the base D7 owner package, and application of the precommitted owner decision procedure.",
        "",
    ]
    return "\n".join(lines)


def _memo(result: dict, bindings: dict, result_sha: str) -> bytes:
    memo = v7_publisher._memo(result, bindings, result_sha)
    memo = memo.replace("# V7 Seven-Point Frontier: Provisional Decision Kit", "# V9 Seven-Point Frontier: D6-Integrated Provisional Decision Kit", 1)
    memo = memo.replace(
        "**Status:** Research only. Global-diversification evidence is complete; no risk point is selected. D3 execution evidence, D5 sleeve tests, final convention/tax reconciliation, and the owner's precommitted decision remain pending.",
        "**Status:** Research only. Base D6 robustness and V8 convention/tax disposition are complete; no risk point is selected. D3 execution and transition evidence, base D7 completion, and the owner's precommitted decision remain pending.",
        1,
    )
    memo = memo.replace("## Country-Local Loss Biographies", _scenario_section(result) + "## Country-Local Loss Biographies", 1)
    return memo.encode("ascii")


def main() -> None:
    sources = (
        (V7, V7_SHA256),
        (V7_REVIEW, V7_REVIEW_SHA256),
        (D6, D6_SHA256),
        (D6_REVIEW, D6_REVIEW_SHA256),
        (V8, V8_SHA256),
        (V8_REVIEW, V8_REVIEW_SHA256),
        (V7_PUBLISHER, V7_PUBLISHER_SHA256),
        (V6_PUBLISHER, V6_PUBLISHER_SHA256),
    )
    for path, expected in sources:
        if _sha(path.read_bytes()) != expected:
            raise ValueError(f"source binding differs: {path.name}")
    base = json.loads(V7.read_text())
    d6 = json.loads(D6.read_text())
    result = v9.compose(base, d6)
    result["source_bindings"] = {
        **result["source_bindings"],
        "v7_convergence_kit": {"path": str(V7.relative_to(ROOT)), "sha256": V7_SHA256},
        "v7_terminal_review": {"path": str(V7_REVIEW.relative_to(ROOT)), "sha256": V7_REVIEW_SHA256},
        "d6_base_robustness": {"path": str(D6.relative_to(ROOT)), "sha256": D6_SHA256},
        "d6_terminal_review": {"path": str(D6_REVIEW.relative_to(ROOT)), "sha256": D6_REVIEW_SHA256},
        "v8_dependency_amendment": {"path": str(V8.relative_to(ROOT)), "sha256": V8_SHA256},
        "v8_terminal_review": {"path": str(V8_REVIEW.relative_to(ROOT)), "sha256": V8_REVIEW_SHA256},
        "v7_memo_publisher": {"path": str(V7_PUBLISHER.relative_to(ROOT)), "sha256": V7_PUBLISHER_SHA256},
        "v6_memo_publisher": {"path": str(V6_PUBLISHER.relative_to(ROOT)), "sha256": V6_PUBLISHER_SHA256},
    }
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, result["source_bindings"], _sha(raw))
    publication_status = _publish_pair(raw, memo)
    print(json.dumps({"json_sha256": _sha(raw), "memo_sha256": _sha(memo), "publication_status": publication_status}, sort_keys=True))


if __name__ == "__main__":
    main()
