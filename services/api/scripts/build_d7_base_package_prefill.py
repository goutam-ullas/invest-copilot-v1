#!/usr/bin/env python3
"""Publish the public-evidence-only D7 base owner-package prefill."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "services/api"))

from app.fund_policy import d7_base_package_prefill as prefill  # noqa: E402


DOCS = ROOT / "docs/fund"
V9 = DOCS / "v9-frontier-convergence-kit-v1-2026-08-15.json"
V9_REVIEW = DOCS / "v9-frontier-convergence-kit-v1-terminal-independent-review-2026-08-15.md"
D7_DESIGN = DOCS / "strategic-measurement-owner-package-d7-design-2026-08-14.md"
D7_SOURCE_SPEC = DOCS / "strategic-measurement-d7-source-admission-specification-2026-08-14.md"
D7_IDENTITY = DOCS / "strategic-measurement-d7-benchmark-identity-resolution-2026-08-14.md"
D7_SOURCE_RECEIPT = DOCS / "strategic-measurement-d7-source-package-receipt-v2-2026-08-15.json"
D7_GROSS_RECEIPT = DOCS / "strategic-measurement-d7-gross-benchmark-panel-receipt-v3-2026-08-15.json"
D7_SCOREBOARD = ROOT / "services/api/app/fund_policy/strategic_measurement_d7.py"
PREFILL_KERNEL = ROOT / "services/api/app/fund_policy/d7_base_package_prefill.py"
PREFILL_PUBLISHER = Path(__file__).resolve()
PREFILL_TESTS = ROOT / "services/api/tests/test_d7_base_package_prefill.py"

SOURCE_HASHES = {
    V9: "ac8b515ce92d7c5582936016add77c89503d783801d0dd665e090537b1f501f2",
    V9_REVIEW: "bf02b9fc9eac2212187f942c8c1e3f6278278675173cf491a86f860fd53485ac",
    D7_DESIGN: "befa1b8fe0cb88361a5eac6ff1152b82d69d4f47a5ef07b077cb363a1110dbc1",
    D7_SOURCE_SPEC: "323071f4fd303f62e9a6286582fb32a5361dc3e274dd6d2e95223d8daf14be9f",
    D7_IDENTITY: "23c1d1a1a1e32ce5e98a765cbf7615521f08a9d4f83833673bc5ce8f4c636972",
    D7_SOURCE_RECEIPT: "8e20f0a76adee4c5f4ca7e831b13144589a137b63e58099bd9f151860f6d37d1",
    D7_GROSS_RECEIPT: "ae72d571959fa4336b4d66c387fa7920ac7b73334f736b83f2998760a2245ec2",
    D7_SCOREBOARD: "0dffbcc52ed6f718819379f4f1c8817e004b79c9ad78e2bba5bcc4e05c497f39",
}
OUTPUT_JSON = DOCS / "d7-base-owner-package-prefill-v1-2026-08-18.json"
OUTPUT_MEMO = DOCS / "d7-base-owner-package-prefill-v1-status-2026-08-18.md"


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_bound(path: Path) -> bytes:
    raw = path.read_bytes()
    if _sha(raw) != SOURCE_HASHES[path]:
        raise ValueError(f"source binding differs: {path.name}")
    return raw


def _bindings() -> dict[str, dict[str, str]]:
    return {
        path.stem: {"path": str(path.relative_to(ROOT)), "sha256": expected}
        for path, expected in SOURCE_HASHES.items()
    }


def _implementation_receipt() -> dict[str, object]:
    files = (PREFILL_KERNEL, PREFILL_PUBLISHER, PREFILL_TESTS)
    return {
        "mechanism": "NON_RECURSIVE_OUTPUT_BINDING",
        "description": "Implementation files are hashed as inputs; their hashes are recorded only in generated outputs.",
        "files": {
            path.stem: {
                "path": str(path.relative_to(ROOT)),
                "sha256": _sha(path.read_bytes()),
            }
            for path in files
        },
    }


def _memo(result: dict, result_sha256: str) -> bytes:
    metrics = [row["metric"] for row in result["measurement_prefill"]["layers"]]
    metrics.append(result["measurement_prefill"]["context"])
    reasons = {
        metric["metric_id"]: ", ".join(metric["unavailable_reasons"])
        for metric in metrics
    }
    gross = result["benchmark_source_readiness"]["gross_series"]
    lines = [
        "# D7 Base Owner-Package Prefill V1: Status",
        "",
        "**Status:** Public evidence prefilled. No risk point is selected and no official D7 metric is available.",
        "",
        "## Included",
        "",
        "- All seven V9 frontier points with modern, country-local, global-century, uncertainty, loss, regret, and D6 scenario evidence preserved.",
        "- 168 D6 portfolio outcomes and 1,008 sleeve contributions, with no probabilities or cross-scenario aggregation.",
        "- V9 provisional owner-tax context reported separately from fund returns.",
        "- Public D7 benchmark-source readiness metadata; this prefill queried no private storage or files.",
        "- Owner-origin tax and convention values were propagated from the already-published, hash-bound V9 artifact.",
        "",
        "## Benchmark Readiness",
        "",
        "| Series | Period | Observations | Standing |",
        "|---|---:|---:|---|",
    ]
    for series_id, series in gross.items():
        lines.append(
            f"| {series_id} | {series['start_month']} to {series['end_month']} | "
            f"{series['observation_count']} | gross research source only |"
        )
    lines += [
        "",
        "The gross panel is not an official after-cost scoreboard. D3 instrument admission and costs remain missing.",
        "",
        "## Unavailable Measurements",
        "",
        "| Metric | Reason |",
        "|---|---|",
    ]
    for metric_id, reason in reasons.items():
        lines.append(f"| {metric_id} | {reason} |")
    lines += [
        "",
        "Selected point, policy weights and bands, volatility-matched context, transition plan, and decision regret remain unavailable. No unavailable value is represented as zero.",
        "",
        "## Remaining",
        "",
        *[f"- {item}" for item in result["remaining_dependencies"]],
        "",
        "## Reproducibility",
        "",
        f"- Prefill JSON SHA-256: `{result_sha256}`",
        *[f"- {name}: `{binding['sha256']}`" for name, binding in result["source_bindings"].items()],
        *[
            f"- implementation {name}: `{binding['sha256']}`"
            for name, binding in result["implementation_receipt"]["files"].items()
        ],
        "",
        "No ranking, selection, allocation, deployment, order, or trade authority is created.",
        "",
    ]
    return "\n".join(lines).encode("ascii")


def _stage(path: Path, raw: bytes) -> Path:
    descriptor, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return temporary


def _restore(path: Path, previous: bytes | None) -> None:
    if previous is None:
        path.unlink(missing_ok=True)
        return
    temporary = _stage(path, previous)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _publish_pair(json_raw: bytes, memo_raw: bytes) -> list[str]:
    targets = ((OUTPUT_JSON, json_raw), (OUTPUT_MEMO, memo_raw))
    _parents = {path.parent.resolve() for path, _ in targets}
    if len(_parents) != 1:
        raise ValueError("transactional outputs must share one directory")
    for path, _ in targets:
        if not path.parent.is_dir() or (path.exists() and not path.is_file()):
            raise ValueError(f"output preflight failed: {path.name}")

    previous = [path.read_bytes() if path.exists() else None for path, _ in targets]
    if all(before == raw for before, (_, raw) in zip(previous, targets, strict=True)):
        return ["ALREADY_IDENTICAL", "ALREADY_IDENTICAL"]

    staged = [_stage(path, raw) for path, raw in targets]
    replaced = 0
    try:
        for temporary, (path, _) in zip(staged, targets, strict=True):
            os.replace(temporary, path)
            replaced += 1
    except BaseException:
        try:
            for index in range(replaced):
                _restore(targets[index][0], previous[index])
        except BaseException as rollback_error:
            raise RuntimeError("D7 publication failed and rollback was incomplete") from rollback_error
        raise
    finally:
        for temporary in staged:
            temporary.unlink(missing_ok=True)

    return [
        "PUBLISHED_NEW" if before is None else "REPLACED_TRANSACTIONALLY"
        for before in previous
    ]


def main() -> None:
    bound = {path: _read_bound(path) for path in SOURCE_HASHES}
    result = prefill.compose(
        json.loads(bound[V9]),
        json.loads(bound[D7_SOURCE_RECEIPT]),
        json.loads(bound[D7_GROSS_RECEIPT]),
    )
    result["source_bindings"] = _bindings()
    result["implementation_receipt"] = _implementation_receipt()
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    memo = _memo(result, _sha(raw))
    statuses = _publish_pair(raw, memo)
    print(json.dumps({
        "json_sha256": _sha(raw),
        "memo_sha256": _sha(memo),
        "publication_status": statuses,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
