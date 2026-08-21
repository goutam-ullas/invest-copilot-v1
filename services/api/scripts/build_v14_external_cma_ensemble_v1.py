#!/usr/bin/env python3
"""Build the pinned mixed-horizon V14 external CMA reference set."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import sys

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services/api"
sys.path.insert(0, str(API))

from app.fund_policy.external_cma_ensemble_v1 import summarize_reference_set, validate_source_content  # noqa: E402


OWNER = "pilot_project_owner_personal_fund"
PRIVATE = API / ".fund-account-truth" / OWNER / "forward-ranges-v14/external-cma-v1"
MANIFEST = ROOT / "docs/fund/v14-external-cma-source-observation-manifest-v2-2026-08-21.json"
REVIEW = ROOT / "docs/fund/v14-l2-independent-adversarial-review-v1-2026-08-21.md"
CSV_OUT = ROOT / "docs/fund/v14-external-cma-ensemble-v1-2026-08-21.csv"
JSON_OUT = ROOT / "docs/fund/v14-external-cma-ensemble-v1-2026-08-21.json"
MEMO_OUT = ROOT / "docs/fund/v14-external-cma-ensemble-v1-2026-08-21.md"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download_official_pdf(url: str) -> bytes:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/124 Safari/537.36",
        "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
    })
    retry = Retry(total=2, connect=2, read=2, backoff_factor=.5, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=frozenset({"GET"}))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    response = session.get(url, timeout=(10, 60))
    response.raise_for_status()
    if not response.content.startswith(b"%PDF") or len(response.content) > 30_000_000:
        raise ValueError("official CMA source is not a bounded PDF")
    return response.content


def main() -> None:
    manifest = json.loads(MANIFEST.read_text())
    PRIVATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    source_bindings = {}
    for source_id, spec in manifest["sources"].items():
        content = download_official_pdf(spec["url"])
        actual = validate_source_content(content, spec["sha256"])
        path = PRIVATE / f"{source_id}.pdf"
        path.write_bytes(content)
        os.chmod(path, 0o600)
        source_bindings[source_id] = {"url": spec["url"], "sha256": actual, "bytes": len(content), "private_reference": str(path.relative_to(ROOT))}
    rows = manifest["observations"]
    summary = summarize_reference_set(rows)
    with CSV_OUT.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    values = [float(row["return_value"]) for row in rows]
    content_sanity = {
        "row_count": len(rows), "unique_provider_source_asset_count": len({(row["provider"], row["source_asset"]) for row in rows}),
        "minimum": min(values), "maximum": max(values),
        "negative": sum(value < 0 for value in values), "zero": sum(value == 0 for value in values), "positive": sum(value > 0 for value in values),
        "first_three": rows[:3], "last_three": rows[-3:],
        "review_countersignature": {"path": str(REVIEW.relative_to(ROOT)), "sha256": sha(REVIEW)},
    }
    result = {
        "schema_version": "2.0", "artifact": "v14_external_cma_reference_set_v2",
        "status": "PARTIAL_MIXED_HORIZON_EXTERNAL_REFERENCE_SET",
        "observations": rows, "summary": summary,
        "unadmitted_derivations": manifest["unadmitted_derivations"],
        "content_sanity": content_sanity, "source_bindings": source_bindings,
        "bindings": {
            "manifest": sha(MANIFEST), "independent_review": sha(REVIEW),
            "implementation": sha(Path(__file__)),
            "validator": sha(API / "app/fund_policy/external_cma_ensemble_v1.py"),
            "tests": sha(API / "tests/test_external_cma_ensemble_v1.py"),
        },
        "output_csv": {"path": str(CSV_OUT.relative_to(ROOT)), "sha256": sha(CSV_OUT)},
        "claim_boundary": {
            "model_ensemble_range_admitted": False, "median_suppressed": True,
            "mixed_horizon_and_vintage_span_only": True, "short_horizon_use": False,
            "expected_return_calibration": False, "selection": False, "allocation": False,
            "deployment": False, "orders": False, "trades": False,
        },
    }
    JSON_OUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    lines = [
        "# V14 External Capital-Market-Assumption Reference Set v2", "",
        "**Status: partial mixed-horizon external reference set. No ensemble median is admitted.**", "",
        "| Sleeve | Provider references | Exact range | Classification |", "|---|---:|---:|---|",
    ]
    for sleeve, item in summary.items():
        lines.append(f"| {sleeve} | {item['reference_count']} | {item['minimum']:.1%}-{item['maximum']:.1%} | {item['claim_label']} |")
    lines += [
        "", "## Interpretation", "",
        "J.P. Morgan estimates span 10-15 years from 2025-09-30; Amundi estimates span 10 years from 2025-12-31. Where both exist, the displayed range includes horizon, vintage, asset-definition, and model differences. It is not a model-only uncertainty interval and has no ensemble midpoint.",
        "", "Amundi's displayed 1.8% EUR cash return and 5.1% AC Global Equity premium are retained as source inputs, but the derived global-equity total return is unadmitted because the source does not establish the additive versus multiplicative combination rule.",
        "", "Every admitted value is a direct source cell tied to a pinned PDF hash and mapping note. These references inform ten-year assumption sensitivity only and remain before this fund's costs, withholding, and provisional owner tax overlays.",
        "", "No selection, allocation, deployment, orders, or trades are authorized.", "",
    ]
    MEMO_OUT.write_text("\n".join(lines))
    print(json.dumps({"status": result["status"], "result_sha256": sha(JSON_OUT), "csv_sha256": sha(CSV_OUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
