#!/usr/bin/env python3
"""Run the full test suite locally and upload results to the Dawo API.

Usage:
    cd services/api
    PYTHONPATH=. python scripts/push_test_results.py

Optionally set:
    DAWO_API_URL   - API base URL (default: https://api-morning-silence-6501.fly.dev)
    DAWO_API_KEY   - API key for authentication
    DAWO_LOCAL     - Set to "1" to store results directly in local DB (no HTTP)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent  # services/api/

# Test categories matching suite_report.py CATEGORIES
CATEGORIES = [
    {"id": "engines", "title": "Analytical Engines", "icon": "\u2699",
     "description": "Core signal computation engines"},
    {"id": "analyst", "title": "Analyst Pipeline", "icon": "\u2316",
     "description": "Analyst pipeline and coverage management"},
    {"id": "portfolio", "title": "Portfolio & Risk", "icon": "\u25ce",
     "description": "Portfolio analysis and risk analytics"},
    {"id": "advisor", "title": "Advisor & Research", "icon": "\u2637",
     "description": "AI advisor and research tools"},
    {"id": "valuation", "title": "Valuation & Signals", "icon": "\u2261",
     "description": "Valuation models and signal quality"},
    {"id": "infra", "title": "Infrastructure", "icon": "\u2692",
     "description": "API routes, migrations, billing"},
    {"id": "evals", "title": "Eval Framework", "icon": "\u2713",
     "description": "Evaluation framework and calibration"},
]


def run_tests() -> dict:
    """Run full test suite and return structured results."""
    print("Running full test suite...")
    start = time.time()

    with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as f:
        xml_path = f.name

    cmd = [
        sys.executable, "-m", "pytest",
        "tests/",
        f"--junit-xml={xml_path}",
        "-v", "--tb=short", "-q",
        "--no-header",
    ]

    env = {**os.environ, "PYTHONPATH": str(API_DIR)}

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,
            cwd=str(API_DIR),
            env=env,
        )
        print(f"pytest exit code: {result.returncode}")
    except subprocess.TimeoutExpired:
        print("ERROR: Test suite timed out after 600s")
        return {"ok": False, "error": "Timed out"}

    # Parse JUnit XML
    tests = _parse_junit_xml(xml_path)
    try:
        os.unlink(xml_path)
    except OSError:
        pass

    duration_s = round(time.time() - start, 2)

    # Group tests by file → category
    file_tests: dict[str, list[dict]] = {}
    for t in tests:
        fn = t.get("file") or "unknown"
        display = fn.replace("tests/", "").replace(".py", "")
        file_tests.setdefault(display, []).append(t)

    # Build category results
    categories = []
    for cat in CATEGORIES:
        cat_files = []
        cat_tests = []
        for fn, tl in sorted(file_tests.items()):
            # Simple heuristic: match file to category
            cat_files.append({
                "name": fn,
                "tests": tl,
                "passed": sum(1 for t in tl if t["status"] == "passed"),
                "failed": sum(1 for t in tl if t["status"] in ("failed", "error")),
            })
            cat_tests.extend(tl)

        # For now, put all tests in the first matching category
        # The actual suite_report.py has file→category mapping
        pass

    # Simpler approach: build single flat result matching suite_report format
    all_files = []
    all_tests_list = []
    for fn, tl in sorted(file_tests.items()):
        all_files.append({
            "name": fn,
            "tests": tl,
            "passed": sum(1 for t in tl if t["status"] == "passed"),
            "failed": sum(1 for t in tl if t["status"] in ("failed", "error")),
        })
        all_tests_list.extend(tl)

    # Build the run_all_categories format by loading actual categories from suite_report
    try:
        sys.path.insert(0, str(API_DIR))
        from app.evals.suite_report import CATEGORIES as SUITE_CATS, _cat_meta
        cat_results = _build_category_results(SUITE_CATS, file_tests)
    except ImportError:
        # Fallback: single "all" category
        cat_results = [{
            "ok": True,
            "category": {"id": "all", "title": "All Tests", "icon": "\u2699",
                         "description": "Full test suite", "file_count": len(all_files)},
            "tests": all_tests_list,
            "files": all_files,
            "summary": _compute_summary(all_tests_list),
            "duration_s": duration_s,
        }]

    total = len(all_tests_list)
    passed = sum(1 for t in all_tests_list if t["status"] == "passed")
    failed = sum(1 for t in all_tests_list if t["status"] == "failed")
    errors = sum(1 for t in all_tests_list if t["status"] == "error")
    skipped = sum(1 for t in all_tests_list if t["status"] == "skipped")

    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "duration_s": duration_s,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "errors": errors,
            "skipped": skipped,
            "pass_rate": round(passed / max(total - skipped, 1) * 100, 1),
            "categories": len(cat_results),
        },
        "categories": cat_results,
    }


def _build_category_results(suite_cats: list, file_tests: dict) -> list:
    """Map test files to suite categories using the actual CATEGORIES definition."""
    results = []
    for cat in suite_cats:
        cat_files = []
        cat_tests = []
        for cat_file in cat.get("files", []):
            # cat_file is like "tests/test_consensus.py"
            display = cat_file.replace("tests/", "").replace(".py", "")
            if display in file_tests:
                tl = file_tests[display]
                cat_files.append({
                    "name": display,
                    "tests": tl,
                    "passed": sum(1 for t in tl if t["status"] == "passed"),
                    "failed": sum(1 for t in tl if t["status"] in ("failed", "error")),
                })
                cat_tests.extend(tl)

        from app.evals.suite_report import _cat_meta
        results.append({
            "ok": True,
            "category": _cat_meta(cat),
            "tests": cat_tests,
            "files": cat_files,
            "summary": _compute_summary(cat_tests),
            "duration_s": sum(t.get("duration_ms", 0) for t in cat_tests) / 1000,
        })
    return results


def _compute_summary(tests: list) -> dict:
    passed = sum(1 for t in tests if t["status"] == "passed")
    failed = sum(1 for t in tests if t["status"] == "failed")
    errors = sum(1 for t in tests if t["status"] == "error")
    skipped = sum(1 for t in tests if t["status"] == "skipped")
    total = len(tests)
    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
        "pass_rate": round(passed / max(total - skipped, 1) * 100, 1),
    }


def _parse_junit_xml(xml_path: str) -> list[dict]:
    """Parse JUnit XML into structured test results."""
    tests = []
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except (ET.ParseError, FileNotFoundError):
        return tests

    for testcase in root.iter("testcase"):
        name = testcase.get("name", "unknown")
        classname = testcase.get("classname", "")
        file_attr = testcase.get("file", "")
        time_s = float(testcase.get("time", "0") or "0")

        # Derive file path from classname if file attribute is missing
        # pytest JUnit XML classname: "tests.test_file" or "tests.test_file.TestClass"
        if not file_attr and classname:
            parts = classname.rsplit(".", 1)
            if len(parts) == 2 and parts[1][:1].isupper():
                file_name = parts[0].replace(".", "/") + ".py"
                class_name = parts[1]
            else:
                file_name = classname.replace(".", "/") + ".py"
                class_name = ""
            file_attr = file_name
        else:
            class_name = ""

        status = "passed"
        error = None
        failure = testcase.find("failure")
        if failure is not None:
            status = "failed"
            error = (failure.get("message") or failure.text or "")[:300]
        err = testcase.find("error")
        if err is not None:
            status = "error"
            error = (err.get("message") or err.text or "")[:300]
        skip = testcase.find("skipped")
        if skip is not None:
            status = "skipped"

        tests.append({
            "name": name,
            "class": class_name or classname,
            "file": file_attr,
            "status": status,
            "error": error,
            "duration_ms": round(time_s * 1000, 1),
        })

    return tests


def upload_results(results: dict) -> None:
    """Upload results to the API or store locally."""
    if os.getenv("DAWO_LOCAL", "").lower() in ("1", "true", "yes"):
        print("Storing results in local DB...")
        sys.path.insert(0, str(API_DIR))
        from app.evals.suite_report import cache_suite_results
        cache_suite_results(results)
        print("Done! Results cached locally.")
        return

    import requests

    api_url = os.getenv("DAWO_API_URL", "https://api-morning-silence-6501.fly.dev")
    api_key = os.getenv("DAWO_API_KEY", "")
    if not api_key:
        print("ERROR: DAWO_API_KEY not set. Set it or use DAWO_LOCAL=1 for local storage.")
        sys.exit(1)

    url = f"{api_url}/engines/ops/eval/suite/upload"
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    print(f"Uploading to {url}...")
    resp = requests.post(url, json=results, headers=headers, timeout=30)
    if resp.status_code == 200:
        print(f"Uploaded successfully: {resp.json()}")
    else:
        print(f"Upload failed: {resp.status_code} {resp.text[:200]}")
        sys.exit(1)


if __name__ == "__main__":
    results = run_tests()
    s = results.get("summary", {})
    print(f"\nResults: {s.get('passed', 0)} passed, {s.get('failed', 0)} failed, "
          f"{s.get('skipped', 0)} skipped in {results.get('duration_s', 0)}s")
    upload_results(results)
